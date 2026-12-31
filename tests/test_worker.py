"""No Codex installation or live socket required."""
import json
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))
from shijindu.worker import dispatch
from shijindu.mcp import Bridge, VERSIONS


class WorkerTests(unittest.TestCase):
    def request(self, tag, msg):
        client, server = socket.socketpair()
        with client:
            client.sendall(bytes([tag]) + json.dumps(msg).encode() + b"\n")
            client.shutdown(socket.SHUT_WR)
            dispatch(server, lambda _: str(Path.cwd()))
            data = client.makefile("rb").read()
        self.assertEqual(data[:1], b"+")
        return data[1], json.loads(data[2:]) if data[2:] else None

    def test_isolated_protocol_and_notification(self):
        tag, _ = self.request(0, dict(jsonrpc="2.0", id=1, method="initialize",
                                      params={"protocolVersion":"2024-11-05"}))
        self.assertEqual(VERSIONS[tag-1], "2024-11-05")
        self.assertEqual(self.request(tag, dict(jsonrpc="2.0", method="notifications/initialized")), (tag,None))
        msg = dict(jsonrpc="2.0", method="tools/call", id=3, params={"name":"list_projects"})
        with patch.object(Bridge, "call", return_value={"projects":[]}):
            self.assertIn("error", self.request(0,msg)[1])
            self.assertNotIn("structuredContent", self.request(tag,msg)[1]["result"])
            self.assertIn("structuredContent", self.request(1,msg)[1]["result"])

    def test_unknown_peer_gets_no_handshake(self):
        client, server = socket.socketpair()
        with client:
            dispatch(server, lambda _: None)
            self.assertEqual(client.recv(10), b"")
