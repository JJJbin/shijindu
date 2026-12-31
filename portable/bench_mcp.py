"""macOS only: compare installed app bundles using disposable HOME directories."""
import ctypes as C
import json
import math
from pathlib import Path
import signal
import sqlite3
import statistics
import subprocess as sp
import sys
import tempfile
import time

from clean_build import build_lock

lib = C.CDLL("/usr/lib/libproc.dylib")
clock = time.perf_counter
timebase = (C.c_uint32 * 2)()
C.CDLL(None).mach_timebase_info(C.byref(timebase))
ms_per_tick = timebase[0] / timebase[1] / 1e6


def sample(pids):
    # macOS rusage_info_v2, two 64-bit words of UUID, then uint64_t fields
    totals = [0, 0, 0]
    for pid in pids:
        info = (C.c_uint64 * 64)()
        if lib.proc_pid_rusage(pid, 2, C.byref(info)):
            raise RuntimeError(f"pid exited {pid}")
        for i, value in enumerate((info[8], info[9], info[2] + info[3])):
            totals[i] += value
    return totals


def workers(pids):
    rows = sp.check_output(["ps", "-axo", "pid,ppid,state"], text=True).splitlines()[1:]
    return {int(pid) for pid, parent, state in map(str.split, rows)
            if int(parent) in pids and not state.startswith("Z")}


def batch(clients, method, **params):
    raw = json.dumps(dict(jsonrpc="2.0", method=method, params=params, id=1)) + "\n"
    start = clock()
    for p in clients:
        p.stdin.write(raw)
        p.stdin.flush()
    output = []
    for p in clients:
        reply = p.stdout.readline()
        assert reply, (method, p.pid, p.poll())
        output.append(json.loads(reply)["result"])
    return (clock()-start)*1000, output


def compare(app, n, home, pooled, idle=False):
    exe = app.resolve() / "Contents/MacOS/ProgressHost"
    env = dict(HOME=str(home), CODEX_HOME=str(home/".codex"), PATH="/no-python", LANG="en_US.UTF-8")
    folders = [home/name for name in ("Alpha", "Beta", "Unapproved")]
    for folder in folders:
        folder.mkdir()
        if folder != folders[-1]:
            sp.run([exe, "add", folder, "reports"], check=True, env=env, stdout=sp.DEVNULL)
    clients = []
    def client(folder):
        p = sp.Popen([exe, "mcp"], cwd=folder, env=env, text=True, stdin=sp.PIPE, stdout=sp.PIPE)
        clients.append(p)
        return p
    def verify(rows):
        for i, row in enumerate(rows):
            assert not row["isError"]
            data = row["structuredContent"]
            assert len(data["projects"]) == 1
            assert data["projects"][0]["label"] == folders[i % 2].name
    try:
        start = clock()
        for i in range(n):
            client(folders[i % 2])
        batch(clients, "initialize", protocolVersion="2025-11-25")
        assert all(len(r["tools"]) == 8 for r in batch(clients, "tools/list")[1])
        cold = (clock()-start)*1000
        pids = {p.pid for p in clients}
        children = workers(pids)
        assert len(children) == int(pooled), children
        group = pids | children
        call = dict(name="list_projects", arguments={})
        verify(batch(clients, "tools/call", **call)[1])
        before = sample(group)
        times = []
        for _ in range(30):
            ms, rows = batch(clients, "tools/call", **call)
            verify(rows)
            times.append(ms)
        rss, phys, cpu = sample(group)
        print(json.dumps(dict(mode="shared" if pooled else "original", clients=n,
            processes=len(group), rss_MiB=round(rss/2**20, 2), footprint_MiB=round(phys/2**20, 2),
            ready_ms=round(cold, 2), median_batch_ms=round(statistics.median(times), 2),
            p95_batch_ms=round(sorted(times)[math.ceil(.95*len(times))-1], 2),
            cpu_queries_ms=round((cpu-before[2])*ms_per_tick,2), cpu_total_ms=round(cpu*ms_per_tick,2))), flush=True)
        if not idle:
            return
        time.sleep(63)
        assert not workers(pids)
        print("Idle footprint MiB", round(sample(pids)[1]/2**20, 2), flush=True)
        elapsed, rows = batch(clients, "tools/call", **call)
        verify(rows)
        assert len(workers(pids)) == 1
        print("PASS resumed all connections in ms", round(elapsed,2), flush=True)
        a, b = clients[:2]
        outsider = client(folders[2])
        batch([outsider], "initialize")
        assert not batch([outsider], "tools/list")[1][0]["tools"]
        assert batch([outsider], "tools/call", **call)[1][0]["isError"]
        idea = batch([a], "tools/call", name="capture_idea",
                     arguments=dict(text="Alpha-only", request_id="scope-probe"))[1][0]["structuredContent"]
        assert batch([b], "tools/call", name="get_task", arguments={"id":idea["id"]})[1][0]["isError"]
        with sqlite3.connect(home/"Library/Application Support/Shijindu/library.sqlite3") as db:
            grants = json.loads(db.execute("select value from meta where name='folders'").fetchone()[0])
            for item in grants.values():
                if item["label"] == "Alpha":
                    item["enabled"] = False
            db.execute("update meta set value=? where name='folders'", (json.dumps(grants),))
        for i,row in enumerate(batch(clients[:-1], "tools/call", **call)[1]):
            assert row["isError"] == (i % 2 == 0)
        print("PASS unapproved, cross-project read and live revocation", flush=True)
    finally:
        for p in clients:
            p.stdin.close()
        for p in clients:
            assert p.wait(timeout=8)==0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: bench_mcp.py PREVIOUS.app CURRENT.app")
    build_lock()
    signal.alarm(240)
    for count in (1, 5, 10, 20):
        for index, app in enumerate(sys.argv[1:3]):
            with tempfile.TemporaryDirectory() as root:
                compare(Path(app), count, Path(root).resolve(), bool(index), count==20 and index==1)
