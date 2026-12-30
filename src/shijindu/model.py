"""Validation and shared vocabulary for the personal library."""
from datetime import date, datetime, timezone
import hashlib
import json
import re
from urllib.parse import unquote, urlsplit

STATES = {
    "planned": "待安排", "active": "进行中", "decision": "等我决定",
    "acceptance": "等我验收", "external": "等他人", "data": "等数据",
    "paused": "已暂停", "done": "已完成", "cancelled": "已取消",
    "unadopted": "暂不采纳",
}
PRIORITIES = {"": "未设优先级", "high": "优先推进", "normal": "计划推进",
              "observe": "待观察", "low": "暂不投入"}
CONDITIONS = {"required": "必要", "optional": "可选", "conditional": "条件触发"}
RESULT_TYPES = {"report": "报告", "dashboard": "报表", "file": "文件",
                "release": "版本", "conclusion": "结论"}
RESULT_STATES = {"draft": "草稿", "delivered": "已交付", "verified": "已核验"}
KEY = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,220}\Z")


class Problem(Exception):
    def __init__(self, message, status=400, data=None):
        super().__init__(message)
        self.status = status
        self.data = data


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def local_day(zone, instant=None):
    value = datetime.fromisoformat(instant) if instant else datetime.now(timezone.utc)
    return value.astimezone(zone).date()


def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(value):
    return hashlib.sha256(json_text(value).encode()).hexdigest()


def text(value, limit=3000, required=False):
    if not isinstance(value, str) or "\x00" in value:
        raise Problem("请填写文字。")
    if len(value) > limit:
        raise Problem(f"最多可填写 {limit} 个字符。")
    value = value.strip()
    if required and not value:
        raise Problem("请补充必填内容。")
    return value


def field(body, name, limit=3000, required=False):
    return text(body.get(name, ""), limit, required)


def choice(value, options):
    if not isinstance(value, str) or value not in options:
        raise Problem("请选择有效选项。")
    return value


def flag(value):
    if type(value) is not bool:
        raise Problem("请选择有效选项。")
    return value


def key(value):
    if not isinstance(value, str) or not KEY.fullmatch(value):
        raise Problem("记录编号无效。")
    return value


def day(value):
    if not value:
        return ""
    if not isinstance(value, str):
        raise Problem("日期格式应为年-月-日。")
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value or not 1900 <= parsed.year <= 2199:
            raise ValueError()
        return value
    except ValueError:
        raise Problem("日期格式应为年-月-日。") from None


def rows(value, limit=40):
    if not isinstance(value, list) or len(value) > limit or not all(isinstance(v, dict) for v in value):
        raise Problem(f"该列表最多接收 {limit} 条有效记录。")
    return value


def keys(value, limit=40):
    if not isinstance(value, list) or len(value) > limit:
        raise Problem(f"该列表最多接收 {limit} 条有效引用。")
    return list(dict.fromkeys(key(v) for v in value))


def safe_url(value):
    value = text(value, 1000)
    if not value:
        return ""
    try:
        url = urlsplit(value)
        if (url.scheme != "https" or not url.hostname or url.username or url.password or url.query
                or not url.path.startswith("/") or re.search(r"[\s\\\x00-\x1f]", unquote(value))
                or any(part in (".", "..") for part in unquote(url.path).split("/"))):
            raise ValueError()
    except ValueError:
        raise Problem("只接受无登录信息的 HTTPS 链接。请移除查询参数。") from None
    return value


def headline(value):
    line = next((line.strip() for line in value.splitlines() if line.strip()), "未命名")
    return line if len(line) <= 180 else line[:179] + "…"
