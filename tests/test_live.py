"""Tests for fluor --watch: tailing a growing session and the local server."""
import http.client
import json
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fluor.cli import render  # noqa: E402
from fluor.live import LiveSession, make_handler  # noqa: E402

SOURCE = "class Cart:\n    def add(self, x):\n        self.items.append(x)\n\n\nclass Pricing:\n    RATE = 2\n"


def use(call_id, name, inp, ts="2026-12-04T10:00:00Z"):
    return {"type": "assistant", "timestamp": ts, "message": {"content": [{"type": "tool_use", "id": call_id, "name": name, "input": inp}]}}


def result(call_id, ts="2026-12-04T10:00:01Z", error=False, extra=None):
    e = {"type": "user", "timestamp": ts, "message": {"content": [{"type": "tool_result", "tool_use_id": call_id, "is_error": error, "content": "ok"}]}}
    e.update(extra or {})
    return e


def append(path, *entries, partial=False):
    with open(path, "a", encoding="utf-8") as f:
        for e in entries:
            f.write(json.dumps(e) + ("" if partial else "\n"))


class LiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.project = base / "project"
        self.project.mkdir()
        self.src = self.project / "shop.py"
        self.src.write_text(SOURCE, encoding="utf-8")
        self.logs = base / "logs"
        self.logs.mkdir()
        self.main = self.logs / "s1.jsonl"
        append(self.main, use("r1", "Read", {"file_path": str(self.src)}), result("r1"))

    def tearDown(self):
        self.tmp.cleanup()

    def session(self):
        return LiveSession(self.project, [str(self.logs)])

    def test_reads_the_session_so_far(self):
        s = self.session()
        events, classes, since, started, n = s.snapshot()
        self.assertEqual(sorted(e["class"] for e in events), ["Cart", "Pricing"])
        self.assertEqual({e["agent"] for e in events}, {"Main"})
        self.assertEqual(n, 1)
        self.assertEqual(started, "2026-12-04T10:00:00Z")

    def test_new_lines_become_messages(self):
        s = self.session()
        _, _, since, _, _ = s.snapshot()
        # an edit whose result is only half written yet: nothing until the line is complete
        append(self.main, use("e1", "Edit", {"file_path": str(self.src), "old_string": "RATE = 2", "new_string": "RATE = 3"}))
        self.src.write_text(SOURCE.replace("RATE = 2", "RATE = 3"), encoding="utf-8")
        append(self.main, result("e1"), partial=True)
        s.poll()
        self.assertEqual(len(s.messages), since)
        with open(self.main, "a", encoding="utf-8") as f:
            f.write("\n")
        s.poll()
        new = s.messages[since:]
        self.assertEqual([(m["type"], m["event"]["class"], m["event"]["action"]) for m in new], [("event", "Pricing", "edit")])

    def test_subagent_is_named_when_it_finishes(self):
        s = self.session()
        sub = self.logs / "s1" / "subagents" / "agent-abc123def456.jsonl"
        sub.parent.mkdir(parents=True)
        append(sub, use("x1", "Read", {"file_path": str(self.src), "offset": 6, "limit": 2}), result("x1"))
        s.poll()
        self.assertIn("Subagent 1", {e["agent"] for e in s.events})
        append(self.main, use("a1", "Agent", {"subagent_type": "Explore", "prompt": "secret"}),
               result("a1", extra={"toolUseResult": {"agentId": "abc123def456", "agentType": "Explore"}}))
        s.poll()
        self.assertEqual({e["agent"] for e in s.events}, {"Main", "Explore"})
        self.assertIn({"type": "rename", "from": "Subagent 1", "to": "Explore"},
                      [{k: m[k] for k in ("type", "from", "to")} for m in s.messages if m["type"] == "rename"])

    def test_new_class_is_picked_up(self):
        s = self.session()
        new_src = SOURCE + "\n\nclass Coupon:\n    pass\n"
        self.src.write_text(new_src, encoding="utf-8")
        append(self.main, use("w1", "Edit", {"file_path": str(self.src), "old_string": "RATE = 2\n", "new_string": "RATE = 2\n\n\nclass Coupon:\n    pass\n"}),
               result("w1"))
        s.poll()
        self.assertIn("Coupon", [m["event"]["class"] for m in s.messages if m["type"] == "event"])
        self.assertTrue(any(m["type"] == "classes" for m in s.messages))

    def test_every_event_class_has_a_tile(self):
        s = self.session()
        # an edit outside any class maps to the file tile; a later edit re-parses the file
        append(self.main, use("e1", "Edit", {"file_path": str(self.src), "old_string": "zzz", "new_string": "not in file"}), result("e1"),
               use("e2", "Edit", {"file_path": str(self.src), "old_string": "RATE = 1", "new_string": "RATE = 2"}), result("e2"))
        s.poll()
        events, classes, *_ = s.snapshot()
        self.assertLessEqual({e["class"] for e in events}, {c["class"] for c in classes})

    def test_server(self):
        s = self.session()
        port = [0]
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(s, render, "project", port))
        httpd.daemon_threads = True
        port[0] = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", port[0], timeout=5)
            c.request("GET", "/")
            r = c.getresponse()
            page = r.read().decode("utf-8")
            self.assertEqual(r.status, 200)
            self.assertIn('"live":{"since":', page)
            self.assertNotIn(self.tmp.name.replace("\\", "\\\\"), page)

            c = http.client.HTTPConnection("127.0.0.1", port[0], timeout=5)
            c.request("GET", "/", headers={"Host": "evil.example:80"})
            self.assertEqual(c.getresponse().status, 403)

            append(self.main, use("r2", "Read", {"file_path": str(self.src)}, ts="2026-12-04T10:05:00Z"), result("r2"))
            s.poll()
            c = http.client.HTTPConnection("127.0.0.1", port[0], timeout=5)
            c.request("GET", "/stream?since=0")
            r = c.getresponse()
            self.assertEqual(r.getheader("Content-Type"), "text/event-stream")
            line = r.fp.readline().decode("utf-8")
            batch = json.loads(line[len("data: "):])
            self.assertEqual([m["i"] for m in batch], list(range(len(batch))))
            self.assertTrue(all(m["type"] == "event" for m in batch))
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
