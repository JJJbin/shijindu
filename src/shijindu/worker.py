"""Local, short-lived MCP request worker. No session registry or project cache."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
import socket
import os
import fcntl
import threading

from .catalog import DATA
from .mcp import Bridge, LIMIT, VERSIONS, serve


def dispatch(conn, directory):
    with conn:
        try:
            path = directory(conn.fileno())
            if not path:
                return
            conn.settimeout(30)
            conn.sendall(b"+")
            with conn.makefile("rb") as source:
                tag = source.read(1)
                if not tag or tag[0] > len(VERSIONS):
                    return
                raw = source.readline(LIMIT + 1)
                if not raw or len(raw) > LIMIT:
                    return
            state = [VERSIONS[tag[0]-1] if tag[0] else None]
            reply = BytesIO()
            serve(BytesIO(raw), reply, Bridge(DATA, Path(path)), state)
            version = VERSIONS.index(state[0])+1 if state[0] else 0
            conn.sendall(bytes([version]) + reply.getvalue())
        except (OSError, ValueError, RuntimeError):
            return


def run():
    import _local_peer
    slots = threading.BoundedSemaphore(32)
    with ThreadPoolExecutor(max_workers=4) as pool, socket.socket(fileno=_local_peer.listener) as server:
        endpoint = Path(server.getsockname())
        server.settimeout(60)
        while True:
            slots.acquire()
            try:
                conn, _ = server.accept()
            except TimeoutError:
                # Retire before accepting another request. A racing client retries
                # the handshake only, never a partially executed write.
                fd = os.open(endpoint.parent, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX)
                    endpoint.unlink(missing_ok=True)
                    server.close()
                finally:
                    os.close(fd)
                return
            pool.submit(dispatch, conn, _local_peer.directory).add_done_callback(lambda _: slots.release())
