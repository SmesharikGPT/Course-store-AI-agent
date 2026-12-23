import json
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import store
from server import Server


class ChatTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db_path = Path(folder.name) / "shop.db"
        self.server = Server(0, self.db_path)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.key = self.post("start", {})["session"]

    def post(self, path, data, origin=None):
        headers = {"Content-Type": "application/json", "Origin": origin or self.server.origin,
                   "X-Session": getattr(self, "key", "")}
        request = Request(self.server.origin + "/api/" + path, json.dumps(data).encode(), headers)
        with urlopen(request, timeout=5) as response:
            return json.load(response)

    def test_origin(self):
        with self.assertRaises(HTTPError) as error:
            self.post("start", {}, "https://example.org")
        self.assertEqual(error.exception.code, 403)

    def test_expired_session(self):
        self.server.chats[self.key].updated -= 1900
        with self.assertRaises(HTTPError) as error:
            self.post("chat", {"message": "Привет", "mode": "single"})
        self.assertEqual(error.exception.code, 410)

    @patch("agent.plan", return_value=("refund", 0))
    def test_approval_is_isolated(self, planner):
        answer = self.post("chat", {"message": "Вернуть A-107 anna.belova@example.com", "mode": "single"})
        self.assertEqual(answer["action"], "refund")
        decision = {"token": answer["token"], "approve": True, "amount": 9900, "number": "A-102"}
        original = self.key
        self.key = ""
        self.key = self.post("start", {})["session"]
        self.assertIn("устарело", self.post("decision", decision)["text"])
        self.key = original
        self.assertIn("7920", self.post("decision", decision)["text"])
        self.assertIn("устарело", self.post("decision", decision)["text"])
        with closing(store.connect(self.db_path)) as db:
            refund = db.execute("SELECT amount FROM refunds WHERE order_id='A-107'").fetchone()
            other = db.execute("SELECT status FROM orders WHERE id='A-102'").fetchone()
            self.assertEqual(refund[0], 7920)
            self.assertEqual(other[0], "paid")

    def test_confirmation_must_be_boolean(self):
        with self.assertRaises(HTTPError) as error:
            self.post("decision", {"token": "x", "approve": "false"})
        self.assertEqual(error.exception.code, 400)
