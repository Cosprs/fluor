"""Tests for fluor.ingest and the fluor command, built on small synthetic transcripts.

Run from the repo root:  python -m unittest discover tests
"""
import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_module(*args):
    return subprocess.run([sys.executable, "-m", *args], cwd=ROOT, capture_output=True, text=True)

SOURCE = textwrap.dedent('''\
    class Cart:
        def add(self, item):
            self.items.append(item)

        def total(self):
            return sum(i.price for i in self.items)


    class Pricing:
        RATE = 2

        def apply(self, order):
            return order.total * self.RATE
''')

SECRET_PROMPT = "please fix the bug, my api key is FAKE-KEY-0000 and mail me at someone@example.com"


def tool_use(call_id, name, inp):
    return {"type": "assistant", "timestamp": "2026-12-01T10:00:00Z",
            "message": {"role": "assistant", "content": [{"type": "tool_use", "id": call_id, "name": name, "input": inp}]}}


def tool_result(call_id, text="ok", error=False):
    return {"type": "user", "timestamp": "2026-12-01T10:00:01Z",
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": call_id, "is_error": error, "content": text}]}}


class IngestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.project = base / "project"
        (self.project / "app").mkdir(parents=True)
        self.src = self.project / "app" / "shop.py"
        self.src.write_text(SOURCE, encoding="utf-8")
        (self.project / "README.md").write_text("# demo\n", encoding="utf-8")
        self.logs = base / "logs"
        (self.logs / "sess1" / "subagents").mkdir(parents=True)
        self.out = base / "out"
        outside = base / "elsewhere.py"
        outside.write_text("class Hidden: pass\n", encoding="utf-8")

        f = str(self.src)
        main = [
            {"type": "user", "timestamp": "2026-12-01T09:59:00Z", "message": {"role": "user", "content": SECRET_PROMPT}},
            # Read of lines 9-13 only -> Pricing
            tool_use("r1", "Read", {"file_path": f, "offset": 9, "limit": 5}), tool_result("r1", SOURCE),
            # Edit inside Cart.total -> Cart
            tool_use("e1", "Edit", {"file_path": f, "old_string": "return sum(x)", "new_string": "return sum(i.price for i in self.items)"}),
            tool_result("e1"),
            # Failed edit on Pricing
            tool_use("e2", "Edit", {"file_path": f, "old_string": "RATE = 1", "new_string": "RATE = 2"}), tool_result("e2", "no match", error=True),
            # Non-Python file -> file-level entry
            tool_use("e3", "Edit", {"file_path": str(self.project / "README.md"), "old_string": "#", "new_string": "# demo"}), tool_result("e3"),
            # Outside the project -> must be dropped entirely
            tool_use("r2", "Read", {"file_path": str(outside)}), tool_result("r2"),
            # A subagent, whose id comes back in the tool result
            tool_use("a1", "Agent", {"subagent_type": "Explore", "description": "secret task", "prompt": SECRET_PROMPT}),
            tool_result("a1", "done. agentId: abc123def456 (use SendMessage...)"),
            # Internal duplicate of a tool call without a timestamp (must not override)
            {"type": "api-request", "message": {"content": [{"type": "tool_use", "id": "e1", "name": "Edit", "input": {}}]}},
        ]
        sub = [tool_use("s1", "Read", {"file_path": f}), tool_result("s1", SOURCE)]
        (self.logs / "sess1.jsonl").write_text("\n".join(json.dumps(x) for x in main), encoding="utf-8")
        (self.logs / "sess1" / "subagents" / "agent-abc123def456.jsonl").write_text("\n".join(json.dumps(x) for x in sub), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_ingest(self):
        res = run_module("fluor.ingest", "--root", str(self.project), "--logs", str(self.logs), "--out", str(self.out))
        self.assertEqual(res.returncode, 0, res.stderr)
        log = json.loads((self.out / "agent_log.json").read_text(encoding="utf-8"))["rows"]
        classes = json.loads((self.out / "classes.json").read_text(encoding="utf-8"))["rows"]
        return log, classes

    def test_maps_actions_to_classes(self):
        log, _ = self.run_ingest()
        got = sorted((r["agent"], r["action"], r["class"], r["outcome"]) for r in log)
        self.assertEqual(got, sorted([
            ("Main", "read", "Pricing", "ok"),
            ("Main", "edit", "Cart", "ok"),
            ("Main", "edit", "Pricing", "failed"),
            ("Main", "edit", "README.md", "ok"),
            ("Explore", "read", "Cart", "ok"),
            ("Explore", "read", "Pricing", "ok"),
        ]))

    def test_only_allowlisted_fields_and_relative_paths(self):
        log, classes = self.run_ingest()
        for r in log:
            self.assertEqual(set(r), {"ts", "day", "agent", "class", "file", "action", "lines_changed", "outcome"})
            self.assertFalse(Path(r["file"]).is_absolute())
        self.assertNotIn("Hidden", {c["class"] for c in classes})

    def test_nothing_secret_reaches_the_output(self):
        self.run_ingest()
        for name in ("agent_log.json", "classes.json"):
            data = json.loads((self.out / name).read_text(encoding="utf-8"))
            rows = json.dumps(data["rows"])
            for needle in ("FAKE-KEY", "example.com", "secret task", "abc123def456", "elsewhere", self.tmp.name, "sess1"):
                self.assertNotIn(needle, rows, f"{needle!r} leaked into {name}")

    def test_cli_writes_a_standalone_page(self):
        page = Path(self.tmp.name) / "map.html"
        res = run_module("fluor", "--root", str(self.project), "--logs", str(self.logs), "--out", str(page), "--no-open")
        self.assertEqual(res.returncode, 0, res.stderr)
        text = page.read_text(encoding="utf-8")
        self.assertNotIn("__FLUOR_DATA__", text)
        self.assertNotIn("<script src", text)          # nothing loaded from the network
        data = text.split('<script id="fluor-data" type="application/json">', 1)[1].split("</script>", 1)[0]
        payload = json.loads(data)
        self.assertEqual(payload["project"], "project")
        self.assertEqual({e["class"] for e in payload["events"]}, {"Cart", "Pricing", "README.md"})
        for needle in ("FAKE-KEY", "example.com", "secret task", "abc123def456", self.tmp.name):
            self.assertNotIn(needle, text)

    def test_data_cannot_break_out_of_the_page(self):
        # A class name containing </script> must stay inert data.
        self.src.write_text("class Ok:\n    pass\n", encoding="utf-8")
        sys.path.insert(0, str(ROOT))
        from fluor.cli import render
        page = render("p", [{"ts": "2026-12-01T10:00:00Z", "day": "2026-12-01", "agent": "Main", "class": "</script><b>x",
                             "file": "a.py", "action": "read", "lines_changed": 0, "outcome": "ok"}],
                      [{"class": "</script><b>x", "file": "a.py"}], 1, False)
        data = page.split('<script id="fluor-data" type="application/json">', 1)[1]
        self.assertEqual(data.count("</script>"), 2)  # the data block's own and the app script's, nothing injected

    def test_demo(self):
        page = Path(self.tmp.name) / "demo.html"
        res = run_module("fluor", "--demo", "--out", str(page), "--no-open")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("sample data", res.stdout)


if __name__ == "__main__":
    unittest.main()
