"""Loopback-only HTTP API. The browser and CLI use the same transactional library."""
from http import HTTPStatus
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import logging
from pathlib import Path
import secrets
import sqlite3
from urllib.parse import quote, urlsplit

from .history import History
from .catalog import folders
from .model import CONDITIONS, PRIORITIES, RESULT_STATES, RESULT_TYPES, STATES, Problem, json_text, key
from .sources import STATUS, read_at

WEB = Path(__file__).resolve().parents[1] / "web"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/digest.js": ("digest.js", "text/javascript; charset=utf-8"),
    "/codex.js": ("codex.js", "text/javascript; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/interactions.js": ("interactions.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
                               "connect-src 'self'; img-src 'self'; base-uri 'none'; "
                               "form-action 'self'; frame-ancestors 'none'",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}
CONSTANTS = {"states": STATES, "priority": PRIORITIES, "conditions": CONDITIONS,
             "resultTypes": RESULT_TYPES, "resultStates": RESULT_STATES, "sourceStatus": STATUS}
MAX_BODY = 160_000
LOG = logging.getLogger(__name__)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, lib, work, data):
        super().__init__(("127.0.0.1", port), Handler)
        self.lib = lib
        self.work = work
        from .inference import Review
        self.history = History(data)
        self.review = Review(self.history)
        from .automation import Automation
        import threading
        self.auto = Automation(self.history,self.review)
        threading.Thread(target=self.auto.background,daemon=True).start()
        self.files = data / "files"
        self.token = secrets.token_urlsafe(32)
        self.session = secrets.token_urlsafe(32)
        self.csrf = secrets.token_urlsafe(32)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = f"http://{self.host}"
        self.cookie = f"sj_{self.server_port}"


    def server_close(self):
        self.auto.close()
        self.review.clear()
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    server_version = "Shijindu"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(12)

    def log_message(self, *_):
        # URLs, record numbers and request contents are personal.
        pass

    def send_payload(self, data, *, status=200, kind="application/json; charset=utf-8", headers=None):
        content = data if isinstance(data, bytes) else json_text(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        for name, value in (HEADERS | (headers or {})).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def error(self, problem):
        self.send_payload({"error": str(problem), "data": problem.data}, status=problem.status)

    def authorized(self, write=False):
        server = self.server
        bearer = self.headers.get("Authorization", "")
        if hmac.compare_digest(bearer.encode(), ("Bearer " + server.token).encode()):
            if self.headers.get("Origin") not in (None, server.origin):
                raise Problem("请求来自其他页面。", 403)
            return
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            raise Problem("请从拾进度首页打开。", 403) from None
        cookie = cookies.get(server.cookie)
        if not cookie or not hmac.compare_digest(cookie.value.encode(), server.session.encode()):
            raise Problem("请重新打开拾进度首页。", 403)
        if write and (self.headers.get("Origin") != server.origin or
                      not hmac.compare_digest(self.headers.get("X-Shijindu", "").encode(), server.csrf.encode())):
            raise Problem("无法确认该写请求来自拾进度页面。", 403)

    def route(self, write=False):
        if self.headers.get_all("Host") != [self.server.host]:
            raise Problem("请使用启动时给出的本机地址。", 403)
        if self.headers.get("Sec-Fetch-Site") == "cross-site" and self.path != "/":
            raise Problem("请从拾进度页面访问。", 403)
        parts = urlsplit(self.path)
        if parts.scheme or parts.netloc or parts.query or parts.fragment or "%" in parts.path:
            raise Problem("地址无效。", 404)
        path = parts.path
        if not write and path in STATIC:
            filename, kind = STATIC[path]
            headers = {}
            self.authorized(False)
            if path == "/":
                headers["Set-Cookie"] = (f"{self.server.cookie}={self.server.session};"
                                         " Path=/; HttpOnly; SameSite=Strict")
            self.send_payload((WEB / filename).read_bytes(), kind=kind, headers=headers)
            return
        if not path.startswith("/api/"):
            raise Problem("找不到该页面。", 404)
        self.authorized(write)
        result = self.post(path) if write else self.get(path)
        if result is not None:
            self.send_payload(result)

    def get(self, path):
        lib, work = self.server.lib, self.server.work
        if path == "/api/state":
            return {**lib.overview(work), "constants": CONSTANTS, "csrf": self.server.csrf}
        if path == "/api/work/scope":
            return work.preview()
        if path.startswith("/api/items/"):
            return lib.get(key(path.removeprefix("/api/items/")))
        if path.startswith("/api/reviews/"):
            return lib.get_review(key(path.removeprefix("/api/reviews/")))
        if path.startswith("/api/files/"):
            _, _, _, item_id, result_id = path.split("/", 4)
            item = lib.get(key(item_id))["item"]
            match = next((v for v in item["results"] if v["id"] == key(result_id)), None)
            if not match or not match.get("file"):
                raise Problem("该成果没有本机附件。", 404)
            relative = match["file"]
            try:
                content, _ = read_at(self.server.files, relative, limit=16_000_000, binary=True)
            except (ValueError, OSError):
                raise Problem("本机文件暂不可读。成果摘要依然保存在拾进度。", 404) from None
            filename = quote(Path(relative).name, safe="")
            self.send_payload(content, kind="application/octet-stream",
                              headers={"Content-Disposition": "attachment; filename*=UTF-8''" + filename})
            return None
        raise Problem("找不到该入口。", 404)

    def body(self):
        if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
            raise Problem("请提交 JSON。", 415)
        lengths = self.headers.get_all("Content-Length")
        if not lengths or len(lengths) != 1 or not lengths[0].isdigit():
            raise Problem("请求长度无效。")
        size = int(lengths[0])
        if not 0 < size <= MAX_BODY:
            raise Problem("请求内容过长。", 413)
        def invalid(_):
            raise ValueError()
        try:
            body = json.loads(self.rfile.read(size), parse_constant=invalid)
            # Validate UTF-8 representability before any state change.
            json_text(body).encode()
        except (ValueError, UnicodeError, RecursionError):
            raise Problem("无法读取请求内容。") from None
        if not isinstance(body, dict):
            raise Problem("请提交一份记录。")
        return body

    def post(self, path):
        lib, work = self.server.lib, self.server.work
        body = self.body()
        if path == "/api/automation":
            return self.server.auto.request(body)
        if path == "/api/inference":
            with self.server.history.lock:
                if body.get("action")=="start" and self.server.auto.job:
                    raise Problem("自动整理正在运行，请等待本批完成或先暂停。")
                return self.server.review.request(body)
        if path == "/api/codex":
            with self.server.history.lock:
                if body.get("action")=="select":
                    result=self.server.auto.select(body)
                    self.server.review.clear()
                else:
                    result=self.server.history.request(body)
                result["review"]=self.server.review.request({"action":"poll"})
                result["automation"]=self.server.auto.view()
            from . import lessons
            from .db import meta
            with lib.read() as cx:
                records=meta(cx,"folders",{})
                from .digest import reconcile
                reports=[r for k,v in records.items() if v.get("enabled") and not v.get("relink")
                         for r in meta(cx,"progress:"+k,[])]
                result["items"]=reconcile(result["items"],result["projects"],records,reports)
                from .results import annotate,authorized
                evidence={x["link"]:x for ident in records if authorized(cx,ident)
                          for x in meta(cx,"turn-checks:"+ident,[])}
                for kind in ("items","groups"):
                    result[kind]=[dict(group,entries=[annotate(entry,evidence) for entry in group["entries"]])
                                  for group in result[kind]]
                result["testResults"]=[dict(last,label=entry["label"]) for ident,entry in records.items()
                    if lessons.enabled(cx,ident) and (last:=meta(cx,"last-tests:"+ident,None))]
                result["lessons"]=[dict(row,project=ident,label=entry["label"])
                    for ident,entry in records.items() if lessons.enabled(cx,ident)
                    for row in lessons.review(cx,ident,pool=lessons.history_candidates(cx,ident,self.server.files.parent))]
            return result
        if path == "/api/reviews/preview":
            return lib.preview_review(body, work)
        if path == "/api/evidence/preview":
            return work.evidence(lib, body)
        token = self.headers.get("Idempotency-Key")
        if path == "/api/records":
            result, duplicate = lib.record(token, body, folders(), work.project_for)
        elif path == "/api/seen":
            result, duplicate = lib.mark_seen(token, body)
        elif path == "/api/reviews":
            result, duplicate = lib.save_review(token, body, work)
        elif path == "/api/work/scope":
            result, duplicate = work.authorize(lib, token, body)
        elif path == "/api/work/progress":
            if not hmac.compare_digest(self.headers.get("Authorization", "").encode(),
                                       ("Bearer " + self.server.token).encode()):
                raise Problem("项目简报仅允许本机命令行提交。", 403)
            result, duplicate = work.progress(lib, token, body)
        elif path == "/api/work/refresh":
            result, duplicate = work.refresh(lib, token, body)
        elif path == "/api/projects":
            result, duplicate = work.settings(lib, token, body)
        else:
            raise Problem("找不到该操作。", 404)
        return {**result, "duplicate": duplicate}

    def dispatch(self, write=False):
        try:
            self.route(write)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except Problem as error:
            self.error(error)
        except sqlite3.Error:
            LOG.error("本机个人库操作失败")
            self.error(Problem("本机库暂时无法保存。请重试。", HTTPStatus.SERVICE_UNAVAILABLE))
        except (ValueError, OSError, TypeError):
            LOG.error("本机服务无法完成请求")
            self.error(Problem("本机服务暂时无法完成请求。", HTTPStatus.SERVICE_UNAVAILABLE))

    def do_GET(self):
        self.dispatch()

    def do_HEAD(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch(write=True)
