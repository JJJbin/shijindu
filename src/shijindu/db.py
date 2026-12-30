"""Transactional personal records, append-only history and consistent backups."""
from contextlib import closing, contextmanager
from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import uuid

from .model import (
    CONDITIONS, PRIORITIES, RESULT_STATES, RESULT_TYPES, STATES, Problem, choice,
    day, field, fingerprint, flag, headline, json_text, key, keys, local_day, now, rows, safe_url,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS items (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE, data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, item TEXT NOT NULL REFERENCES items(id),
    rev INTEGER NOT NULL, kind TEXT NOT NULL, occurred TEXT NOT NULL, discovered TEXT NOT NULL,
    comment TEXT NOT NULL, data TEXT NOT NULL, UNIQUE(item, rev)
);
CREATE INDEX IF NOT EXISTS events_dates ON events(occurred, item);
CREATE TABLE IF NOT EXISTS requests (
    token TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, response TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS coverage (project TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS refs (id TEXT PRIMARY KEY, project TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS refs_project ON refs(project);
CREATE TABLE IF NOT EXISTS ref_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, ref TEXT NOT NULL REFERENCES refs(id),
    kind TEXT NOT NULL, occurred TEXT NOT NULL, discovered TEXT NOT NULL, data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reviews (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, start TEXT NOT NULL, saved TEXT NOT NULL,
    data TEXT NOT NULL
);
"""
EDITS = {"edit", "plan", "transition", "pin", "snooze", "unsnooze", "decision", "archive", "restore"}
TERMINAL = {"done", "cancelled", "unadopted"}
IMPACTFUL = {"result", "transition", "decision", "judgment", "progress", "risk", "failure"}


def unpack(row):
    return json.loads(row[0]) if row else None


def meta(cx, name, default=None):
    row = cx.execute("SELECT value FROM meta WHERE name=?", (name,)).fetchone()
    return unpack(row) if row else default


def put_meta(cx, name, value):
    cx.execute("INSERT INTO meta VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
               (name, json_text(value)))


def current(cx, item):
    value = unpack(cx.execute("SELECT data FROM items WHERE id=?", (item,)).fetchone())
    if value is None:
        raise Problem("找不到这条记录。", 404)
    return value


def checked_refs(cx, value, existing=()):
    refs = keys(value)
    for ref in refs:
        if ref in existing:
            continue
        entry = unpack(cx.execute("SELECT data FROM refs WHERE id=?", (ref,)).fetchone())
        if not entry:
            raise Problem("有一张原卡尚未接入。刷新来源后再试。")
        scope = meta(cx, "scope", {})
        if entry["project"] not in scope.get("enabled", []) and not meta(cx, "demo", False):
            raise Problem("该原卡当前不在读取范围内。")
    return refs


def result(body, instant):
    return {
        "id": uuid.uuid4().hex, "title": field(body, "title", 180, True),
        "kind": choice(body.get("kind", "conclusion"), RESULT_TYPES),
        "state": choice(body.get("state", "delivered"), RESULT_STATES),
        "summary": field(body, "summary", 4000, True), "limit": field(body, "limit"),
        "url": safe_url(body.get("url", "")), "file": field(body, "file", 340),
        "occurred": field(body, "occurred", 10),
        "recorded": instant,
    }


class Library:
    def __init__(self, path, *, demo=False, zone=None):
        self.path = Path(path)
        self.zone = zone
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.path.is_symlink() or self.path.parent.is_symlink():
            raise Problem("个人库和所在目录须使用本机实体路径。")
        self.path.touch(mode=0o600, exist_ok=True)
        self.path.chmod(0o600)
        with self.connect() as cx:
            cx.execute("PRAGMA journal_mode=WAL")
            cx.executescript(SCHEMA)
            cx.execute("BEGIN IMMEDIATE")
            if meta(cx, "demo", None) is None:
                put_meta(cx, "demo", demo)
            elif meta(cx, "demo") != demo:
                raise Problem("演示和正式库必须分开。")
            if meta(cx, "schema", 1) != 1:
                raise Problem("此库需要对应版本的拾进度。")
            put_meta(cx, "schema", 1)
        self.demo = demo

    @contextmanager
    def connect(self, write=False):
        with closing(sqlite3.connect(self.path, timeout=8, isolation_level=None)) as cx:
            cx.execute("PRAGMA foreign_keys=ON")
            if write:
                cx.execute("BEGIN IMMEDIATE")
            try:
                yield cx
                if cx.in_transaction:
                    cx.commit()
            except BaseException:
                if cx.in_transaction:
                    cx.rollback()
                raise

    @contextmanager
    def read(self):
        with self.connect() as cx:
            cx.execute("BEGIN")
            yield cx

    def request(self, token, body, callback):
        key(token)
        if len(token) < 16:
            raise Problem("请使用有效的请求编号。")
        digest = fingerprint(body)
        with self.connect(write=True) as cx:
            row = cx.execute("SELECT fingerprint,response FROM requests WHERE token=?", (token,)).fetchone()
            if row:
                if row[0] != digest:
                    raise Problem("该请求编号已用于另一份内容。", 409)
                return json.loads(row[1]), True
            value = callback(cx)
            cx.execute("INSERT INTO requests VALUES(?,?,?)", (token, digest, json_text(value)))
            return value, False

    def record(self, token, body, project_ids, resolve_project=None):
        def save(cx):
            action = field(body, "action", 25, True)
            if action == "capture":
                cwd = body.get("cwd")
                if (resolve_project and not body.get("project") and isinstance(cwd, str)
                        and len(cwd) <= 1000 and Path(cwd).is_absolute()):
                    return self.capture(cx, dict(body, project=resolve_project(cwd)), project_ids)
                return self.capture(cx, body, project_ids)
            item = current(cx, key(body.get("id")))
            if action in EDITS and body.get("rev") != item["rev"]:
                raise Problem("另一处刚更新了这条记录。已保留你的输入。", 409, {"item": item})
            if item["archived"] and action != "restore":
                raise Problem("请先恢复已归档记录，再保存修改。", 409, {"item": item})
            return self.change(cx, action, item, body, project_ids)
        return self.request(token, body, save)

    def capture(self, cx, body, project_ids):
        original = field(body, "text", 12000, True)
        kind = choice(body.get("kind", "idea"), {"idea", "need"})
        instant = now()
        occurred = self.occurrence(body.get("occurred"), instant)
        seq = cx.execute("INSERT INTO items(id,data) VALUES(NULL,'{}')").lastrowid
        ident = f"SJ-{seq:05d}"
        project = choice(body.get("project", ""), set(project_ids) | {""})
        item = {
            "id": ident, "rev": 1, "kind": kind, "original": original,
            "title": field(body, "title", 240) or headline(original), "goal": "",
            "summary": "", "next": "", "owner": "", "acceptance": "", "impact": "",
            "state": "planned", "priority": choice(body.get("priority", ""), PRIORITIES),
            "project": project, "aliases": "", "due": day(body.get("due", "")),
            "follow": "", "snooze": "", "pinned": False, "blocks": False, "archived": False,
            "created": instant, "updated": instant, "activity": instant, "refs": [], "related": [],
            "steps": [], "results": [], "decisions": [], "judgments": [], "notes": [], "plan_basis": "",
        }
        if body.get("ref"):
            item["refs"] = checked_refs(cx, [body["ref"]])
            ref = unpack(cx.execute("SELECT data FROM refs WHERE id=?", (body["ref"],)).fetchone())
            if kind == "need":
                item.update(summary=ref["summary"], next=ref["next"], owner=ref["owner"])
                if ref["status"] == "decision" and ref["proposal"] and not ref.get("stale"):
                    item.update(state="decision", acceptance=ref["proposal"], impact=ref["impact"])
        if body.get("related"):
            other = current(cx, key(body["related"]))
            item["related"] = [other["id"]]
        self.write_item(cx, item, "capture", occurred, instant, "记录原话")
        return {"item": item, "message": "已记在「想法」" if kind == "idea" else "已记在「我的需求」"}

    def occurrence(self, value, instant):
        supplied = day(value)
        if not supplied:
            return instant
        if supplied > local_day(self.zone, instant).isoformat():
            raise Problem("实际发生日期不能晚于今天。")
        return datetime.combine(date.fromisoformat(supplied), time.min).replace(
            tzinfo=self.zone).astimezone(timezone.utc).isoformat(timespec="microseconds")

    def write_item(self, cx, item, action, occurred, instant, comment):
        data = json_text(item)
        if action == "capture":
            number = int(item["id"].split("-")[-1])
            cx.execute("UPDATE items SET id=?,data=? WHERE seq=?", (item["id"], data, number))
        else:
            cx.execute("UPDATE items SET data=? WHERE id=?", (data, item["id"]))
        cx.execute("INSERT INTO events(item,rev,kind,occurred,discovered,comment,data) VALUES(?,?,?,?,?,?,?)",
                   (item["id"], item["rev"], action, occurred, instant, comment, data))

    def change(self, cx, action, item, body, project_ids):
        instant = now()
        occurred = instant
        message = ""
        if action in {"edit", "plan"}:
            self.update_details(cx, action, item, body, project_ids)
            message = "已保存需求计划 · 尚未安排执行" if action == "plan" else "已保存修改"
        elif action == "transition":
            state = choice(body.get("state"), STATES)
            if item["kind"] == "idea" and state not in {"unadopted", "planned"}:
                raise Problem("请先把想法整理成需求。")
            if item["kind"] == "need" and state == "unadopted":
                raise Problem("需求可暂停或取消。")
            if state == item["state"]:
                raise Problem("请选择不同的状态。")
            reason = field(body, "reason", 2000, True)
            if state == "done":
                self.check_completion(item, body)
            item["state"] = state
            if state in TERMINAL:
                item["snooze"] = ""
            message = f"已记为「{STATES[state]}」"
        elif action == "snooze":
            value = day(body.get("date"))
            if not value and not body.get("bookmark"):
                raise Problem("请选择日期或仅收藏。")
            if value and value <= local_day(self.zone, instant).isoformat():
                raise Problem("稍后日期须晚于今天。")
            item["snooze"] = value or "bookmark"
            message = "已放入「稍后看」"
        elif action == "unsnooze":
            item["snooze"] = ""
            message = "已移出「稍后看」"
        elif action == "decision":
            self.update_decision(item, body, instant)
            message = "已记录你的决定 · 尚未下发"
        elif action == "pin":
            item["pinned"] = flag(body.get("value"))
            message = "已置顶" if item["pinned"] else "已取消置顶"
        elif action in {"archive", "restore"}:
            if action == "restore" and not item["archived"]:
                raise Problem("此记录已经在列表中。")
            item["archived"] = action == "archive"
            message = "已归档" if item["archived"] else "已恢复"
        elif action == "note":
            action = choice(body.get("kind", "note"), {"note", "progress", "risk", "failure"})
            occurred = self.occurrence(body.get("occurred"), instant)
            item["notes"].append({"text": field(body, "text", 5000, True), "at": instant,
                                  "kind": action, "occurred": occurred})
            message = "已补充说明"
        elif action == "result":
            value = result(body, instant)
            if value["file"]:
                from .sources import path_parts
                try:
                    path_parts(value["file"])
                except ValueError:
                    raise Problem("文件须使用资料目录内的相对路径。") from None
            occurred = self.occurrence(value["occurred"], instant)
            value["actual"] = occurred
            item["results"].append(value)
            message = "已保存成果"
        elif action == "judgment":
            item["judgments"].append({
                "at": instant, "statement": field(body, "statement", 2500, True),
                "expectation": field(body, "expectation"), "counterexample": field(body, "counterexample"),
                "effect": field(body, "effect"),
            })
            message = "已保存判断"
        else:
            raise Problem("无法识别该操作。")
        item["rev"] += 1
        item["updated"] = instant
        if action in IMPACTFUL:
            item["activity"] = instant
        comment = field(body, "reason", 2000) or message
        if action in {"progress", "risk", "failure"}:
            comment = item["notes"][-1]["text"]
        self.write_item(cx, item, action, occurred, instant, comment)
        return {"item": item, "message": message}

    @staticmethod
    def check_completion(item, body):
        option = choice(body.get("close_basis"), {"verified", "accepted"})
        if option == "accepted":
            field(body, "reason", 2000, True)
            return
        if not any(entry["state"] == "verified" for entry in item["results"]):
            raise Problem("请先补一项已核验成果，或注明你接受的具体范围。")
        if any(step["condition"] == "required" and not step["verified"] for step in item["steps"]):
            raise Problem("还有必要步骤待验收。可以先等验收，或明确注明你接受的范围。")
        if any(step["condition"] == "conditional" and step["trigger"]
               and not step["verified"] for step in item["steps"]):
            raise Problem("已触发的步骤还待验收。")

    @staticmethod
    def update_decision(item, body, instant):
        if item["kind"] != "need" or item["state"] in TERMINAL:
            raise Problem("请先恢复这项需求。")
        action = choice(body.get("choice"), {"accept", "revise", "reopen"})
        note = field(body, "reason", 2000, action != "accept")
        proposal = field(body, "proposal", 5000) or item["acceptance"]
        if action == "accept" and not proposal:
            raise Problem("请填入需要记录的具体方案。")
        item["decisions"].append({
            "choice": action, "reason": note, "proposal": proposal, "impact": item["impact"],
            "at": instant, "execution": "尚未下发",
        })
        item["snooze"] = ""
        item["state"] = "planned" if action == "accept" else "decision"
        if proposal and action != "reopen":
            item["acceptance"] = proposal

    @staticmethod
    def update_details(cx, action, item, body, project_ids):
        for name, maximum in (("title", 240), ("goal", 4000), ("summary", 4000), ("next", 4000),
                              ("owner", 240), ("acceptance", 5000), ("impact", 4000),
                              ("aliases", 1500), ("plan_basis", 3000)):
            if name in body:
                item[name] = field(body, name, maximum, name == "title")
        if "project" in body:
            item["project"] = choice(body["project"], set(project_ids) | {""})
        if "priority" in body:
            item["priority"] = choice(body["priority"], PRIORITIES)
        if "blocks" in body:
            item["blocks"] = flag(body["blocks"])
        for name in ("due", "follow"):
            if name in body:
                item[name] = day(body[name])
        if "refs" in body:
            item["refs"] = checked_refs(cx, body["refs"], item["refs"])
        if "related" in body:
            related = keys(body["related"])
            if item["id"] in related:
                raise Problem("记录不能关联到自身。")
            for other in related:
                current(cx, other)
            item["related"] = related
        if action != "plan":
            return
        item["kind"] = "need"
        if item["state"] == "unadopted":
            item["state"] = "planned"
        if "steps" in body:
            previous = {step["id"]: step for step in item["steps"]}
            updated = []
            for step in rows(body["steps"], 24):
                ident = step.get("id") or uuid.uuid4().hex
                if step.get("id") and (not isinstance(ident, str) or ident not in previous):
                    raise Problem("请重新打开计划后再编辑步骤。")
                if any(old["id"] == ident for old in updated):
                    raise Problem("同一步骤只能出现一次。")
                condition = choice(step.get("condition", "required"), CONDITIONS)
                updated.append({
                    "id": ident, "title": field(step, "title", 240, True), "condition": condition,
                    "basis": field(step, "basis", 2000), "owner": field(step, "owner", 240),
                    "depends": field(step, "depends", 500),
                    "trigger": condition == "conditional" and flag(step.get("trigger", False)),
                    "verified": flag(step.get("verified", False)),
                    "refs": checked_refs(cx, step.get("refs", []), previous.get(ident, {}).get("refs", [])),
                })
            item["steps"] = updated

    def get(self, ident):
        with self.read() as cx:
            item = current(cx, ident)
            history = [dict(rev=r[0], kind=r[1], occurred=r[2], discovered=r[3], comment=r[4],
                            state=json.loads(r[5])["state"])
                       for r in cx.execute("SELECT rev,kind,occurred,discovered,comment,data FROM events "
                                           "WHERE item=? ORDER BY rev DESC", (ident,))]
            return {"item": item, "history": history}

    def overview(self, visible):
        instant = now()
        today = local_day(self.zone, instant)
        with self.read() as cx:
            seen = meta(cx, "seen", "")
            first = datetime.combine(today - timedelta(days=6), time.min).replace(
                tzinfo=self.zone).astimezone(timezone.utc).isoformat(timespec="microseconds")
            values = [json.loads(row[0]) for row in cx.execute("SELECT data FROM items ORDER BY seq DESC")]
            archived = {value["id"] for value in values if value["archived"]}
            feed = {}
            for ident, kind, occurred, discovered, comment, data in cx.execute(
                    "SELECT item,kind,occurred,discovered,comment,data FROM events "
                    "WHERE discovered>? ORDER BY seq", (seen or first,)):
                if kind not in IMPACTFUL or ident in archived:
                    continue
                item = json.loads(data)
                detail = item["results"][-1]["summary"] if kind == "result" else comment
                record = feed.setdefault(ident, {
                    "id": ident, "title": item["title"], "changes": [], "count": 0,
                })
                if detail not in [v["detail"] for v in record["changes"]]:
                    record["changes"].append({"kind": kind, "detail": detail, "occurred": occurred})
                    record["count"] += 1
                record["discovered"] = discovered
            return {
                "items": values, "today": today.isoformat(), "week_start": (today-timedelta(days=today.weekday())).isoformat(),
                "last_seen": seen, "as_of": instant, "demo": self.demo, "feed": list(feed.values()),
                "ref_feed": visible.feed(cx, seen or first),
                "reviews": [dict(id=r[0], kind=r[1], start=r[2], saved=r[3]) for r in
                            cx.execute("SELECT id,kind,start,saved FROM reviews ORDER BY saved DESC")],
                **visible.dashboard(cx),
            }

    def mark_seen(self, token, body):
        def save(cx):
            value = field(body, "through", 40, True)
            instant = now()
            try:
                parsed = datetime.fromisoformat(value)
                if parsed.utcoffset() != timedelta(0) or parsed > datetime.fromisoformat(instant):
                    raise ValueError()
            except ValueError:
                raise Problem("查看时间无效。") from None
            value = parsed.isoformat(timespec="microseconds")
            if value > meta(cx, "seen", ""):
                put_meta(cx, "seen", value)
            return {"message": "已记下查看位置"}
        return self.request(token, body, save)

    def review(self, cx, body, visible):
        kind = choice(body.get("kind"), {"day", "week"})
        raw = field(body, "date", 10, True)
        target = date.fromisoformat(day(raw))
        start = target if kind == "day" else target - timedelta(days=target.weekday())
        today = local_day(self.zone)
        if start > today:
            raise Problem("请选择今天或以前的日期。")
        end = start + timedelta(days=1 if kind == "day" else 7)
        def utc(d):
            return datetime.combine(d, time.min).replace(tzinfo=self.zone).astimezone(
                timezone.utc).isoformat(timespec="microseconds")
        lo, hi = utc(start), utc(end)
        terminal, delivered, changed = {}, {}, {}
        snapshots, activity, cleared_ids, personal_incidents = {}, {}, {}, {}
        waiting = {"data", "external", "acceptance", "decision"}
        for ident, event, occurred, comment, data in cx.execute(
                "SELECT item,kind,occurred,comment,data FROM events WHERE occurred<? ORDER BY occurred,seq", (hi,)):
            value = json.loads(data)
            if event == "capture" or event in IMPACTFUL:
                activity[ident] = occurred
            if event in {"capture", "transition", "decision", "archive", "restore", "plan", "edit",
                         "snooze", "unsnooze", "pin"}:
                previous = snapshots.get(ident)
                snapshots[ident] = value
                if event in {"transition", "decision"} and occurred >= lo and previous:
                    if previous["state"] in waiting and value["state"] in {"planned", "active", "done"}:
                        cleared_ids[ident] = value
            if occurred < lo:
                continue
            if event in {"transition", "decision"}:
                changed[ident] = (value, comment)
                if value["state"] == "done":
                    terminal[ident] = value
            if event == "progress":
                changed[ident] = (value, comment)
            if event in {"risk", "failure"}:
                personal_incidents[(ident, event, comment)] = {
                    "id": ident, "title": value["title"], "next": comment, "kind": event, "occurred": occurred,
                }
            if event == "result":
                entry = value["results"][-1]
                if entry["state"] != "draft":
                    delivered.setdefault(ident, {})[(entry["title"], entry["kind"], entry["summary"])] = entry
        result_values = [{"id": ident, "title": snapshots[ident]["title"], "results": list(by_key.values())}
                         for ident, by_key in delivered.items() if ident in snapshots]
        decisions, followups, stale, cleared = [], [], [], []
        effective_end = min(end - timedelta(days=1), today)
        for ident, item in snapshots.items():
            if item["archived"] or item["kind"] != "need":
                continue
            mini = {"id": ident, "title": item["title"], "state": item["state"], "next": item["next"]}
            if ident in cleared_ids and item["state"] in {"planned", "active", "done"}:
                cleared.append(mini)
            if item["snooze"] == "bookmark" or item["snooze"] > effective_end.isoformat():
                continue
            if item["state"] in {"decision", "acceptance"}:
                decisions.append(mini)
            if item["state"] not in TERMINAL and item["state"] != "paused":
                if (item["follow"] and item["follow"] <= effective_end.isoformat()
                        or item["snooze"] and item["snooze"] <= effective_end.isoformat()):
                    followups.append(mini)
                if not (item["state"] in {"external", "data"} and item["follow"] > effective_end.isoformat()) and (
                        local_day(self.zone, activity.get(ident, item["activity"])) <= effective_end - timedelta(days=7)):
                    stale.append(mini)
        ref_events = visible.review_events(cx, lo, hi)
        decisions.extend(ref_events["decisions"])
        followups.extend(ref_events["followups"])
        suggestions = ([{"id": v["id"], "title": v["title"], "next": v["next"] or "核对跟进条件"}
                        for v in followups] + [{"id": v["id"], "title": v["title"], "next": "核对当前进展"}
                                               for v in stale])
        selected = list({v["id"]: v for v in reversed(suggestions)}.values())[::-1][:3]
        return {
            "kind": kind, "start": start.isoformat(), "end": (end-timedelta(days=1)).isoformat(),
            "decisions": decisions, "followups": followups, "stale": stale, "cleared": cleared,
            "deliveries": result_values, "source": ref_events["changes"], "source_gaps": ref_events["gaps"],
            "incidents": list(personal_incidents.values()),
            "progress": [{"id": ident, "title": value["title"], "next": comment}
                         for ident, (value, comment) in changed.items()
                         if snapshots.get(ident, {}).get("state") not in {"done", "decision", "acceptance"}],
            "completed": [{"id": ident, "title": value["title"]} for ident, value in terminal.items()
                          if snapshots.get(ident, {}).get("state") == "done"],
            "suggestions": selected,
        }

    def preview_review(self, body, visible):
        with self.read() as cx:
            return self.review(cx, body, visible)

    def save_review(self, token, body, visible):
        def save(cx):
            value = self.review(cx, body, visible)
            value.update(id=uuid.uuid4().hex, saved=now())
            cx.execute("INSERT INTO reviews VALUES(?,?,?,?,?)",
                       (value["id"], value["kind"], value["start"], value["saved"], json_text(value)))
            return value
        return self.request(token, body, save)

    def get_review(self, ident):
        with self.read() as cx:
            value = unpack(cx.execute("SELECT data FROM reviews WHERE id=?", (ident,)).fetchone())
            if not value:
                raise Problem("找不到这份回顾。", 404)
            return value

    def backup(self, folder):
        folder = Path(folder)
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if folder.is_symlink():
            raise Problem("备份目录须使用本机实体路径。")
        path = folder / (now().replace(":", "").replace("+00", "Z") + "-" + uuid.uuid4().hex[:6] + ".sqlite3")
        copy_library(self.path, path)
        for old in sorted(folder.glob("????-??-??T*.sqlite3"), reverse=True)[7:]:
            old.unlink(missing_ok=True)
        return path


def copy_library(source, dest):
    source = Path(source)
    dest = Path(dest)
    if source.is_symlink() or not source.is_file() or dest.parent.is_symlink():
        raise Problem("请选择有效的备份文件及实体目录。")
    uri = source.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as inp:
        try:
            valid = inp.execute("SELECT value FROM meta WHERE name='schema'").fetchone()
        except sqlite3.Error:
            valid = None
        if not valid or valid[0] != "1" or inp.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise Problem("备份不是可读取的拾进度库。")
        with _create_private(dest):
            pass
        try:
            with closing(sqlite3.connect(dest)) as out:
                inp.backup(out)
                if (out.execute("PRAGMA integrity_check").fetchone() != ("ok",)
                        or out.execute("PRAGMA foreign_key_check").fetchone()):
                    raise Problem("恢复副本核验失败。")
        except BaseException:
            dest.unlink(missing_ok=True)
            raise


@contextmanager
def _create_private(dest):
    import os
    fd = os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        yield
    finally:
        os.close(fd)
