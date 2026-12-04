"""Live mode: follow a Claude Code session as it happens.

Claude Code appends to its session transcripts as agents work. LiveSession tails
those JSONL files (the session's main transcript and its subagents'), turns each
finished Read/Edit/MultiEdit/Write call into allowlisted events, and keeps an
ordered list of messages for the page. serve() puts that behind a small HTTP
server bound to 127.0.0.1 only: the page loads the current state, then receives
new messages through Server-Sent Events.

Privacy is the same as for a snapshot: events go through ingest.call_events
(allowlisted fields, relative paths, generic agent labels) and each one is
leak-checked before it is kept.
"""
import json
import os
import re
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .ingest import (AGENT_ID_RE, AGENT_TOOLS, EDIT_TOOLS, READ_TOOLS, SKIP_DIRS, CodeMap, IngestError,
                     call_events, check_for_leaks, content_blocks, default_log_dir, long_path)

POLL_SECONDS = 0.6


class Tail:
    """New complete lines of a growing file."""

    def __init__(self, path: Path):
        self.path = path
        self.offset = 0
        self.buffer = b""

    def read_lines(self):
        try:
            with open(long_path(self.path), "rb") as f:
                f.seek(self.offset)
                chunk = f.read()
        except OSError:
            return []
        if not chunk:
            return []
        self.offset += len(chunk)
        data = self.buffer + chunk
        *lines, self.buffer = data.split(b"\n")
        out = []
        for raw in lines:
            try:
                out.append(json.loads(raw.decode("utf-8")))
            except (ValueError, UnicodeDecodeError):
                continue
        return out


class LiveSession:
    def __init__(self, root, logs=None, exclude=(), all_sessions=False):
        SKIP_DIRS.update(exclude or ())
        self.root = Path(os.path.expanduser(str(root))).resolve()
        if not self.root.is_dir():
            raise IngestError("--root is not a folder")
        self.log_dirs = [Path(os.path.expanduser(p)) for p in (logs or [])] or [default_log_dir(self.root)]
        self.code = CodeMap(self.root)
        self.lock = threading.Condition()
        self.messages = []           # every message sent to pages, in order
        self.events = []             # current events (agent labels already renamed)
        self.started = None          # first timestamp of the watched session
        self.tails = {}              # path -> Tail
        self.labels = {}             # path -> agent label
        self.pending = {}            # path -> {tool_use id: (ts, name, input)}
        self.sessions = []           # main transcript paths, in the order they joined
        self.sub_counts = {}         # session index -> number of subagents seen
        self.renamed = set()         # subagent ids already given their type
        self.dropped = 0
        self._classes_key = None

        mains = self._main_files()
        if not mains and not self.log_dirs[0].exists():
            raise IngestError("No Claude Code sessions found for this project yet. Start Claude Code in it, "
                              "or pass the log folder with --logs.")
        if all_sessions:
            initial = sorted(mains, key=lambda p: self._first_ts(p) or "")
        else:
            initial = sorted(mains, key=lambda p: os.path.getmtime(long_path(p)))[-1:]
        self.ignored = set(mains) - set(initial)
        for p in initial:
            self._add_session(p)
        self.poll()

    # ---------------------------------------------------------------- files

    def _main_files(self):
        out = []
        for d in self.log_dirs:
            try:
                names = os.listdir(long_path(d))
            except OSError:
                continue
            out += [d / n for n in names if n.endswith(".jsonl")]
        return out

    @staticmethod
    def _first_ts(path):
        try:
            with open(long_path(path), encoding="utf-8") as f:
                for line in f:
                    try:
                        ts = json.loads(line).get("timestamp")
                    except ValueError:
                        continue
                    if ts:
                        return ts
        except OSError:
            pass
        return None

    def _add_session(self, main: Path):
        self.sessions.append(main)
        i = len(self.sessions)
        self.tails[main] = Tail(main)
        self.labels[main] = self._prefix(i) + "Main"
        self.pending[main] = {}
        self.sub_counts[i] = 0
        if self.started is None:
            self.started = self._first_ts(main)

    def _prefix(self, i):
        return "" if i == 1 else f"S{i} · "

    def _discover(self):
        for main in self._main_files():
            if main not in self.tails and main not in self.ignored:
                self._add_session(main)
        for i, main in enumerate(self.sessions, start=1):
            sub_dir = main.parent / main.name[:-6] / "subagents"
            try:
                names = sorted(os.listdir(long_path(sub_dir)))
            except OSError:
                continue
            for n in names:
                p = sub_dir / n
                if n.endswith(".jsonl") and p not in self.tails:
                    self.sub_counts[i] += 1
                    self.tails[p] = Tail(p)
                    self.labels[p] = f"{self._prefix(i)}Subagent {self.sub_counts[i]}"
                    self.pending[p] = {}

    # ---------------------------------------------------------------- reading

    def poll(self):
        """Read whatever was appended since the last poll. Returns the number of new messages."""
        self._discover()
        new = []
        for path, tail in list(self.tails.items()):
            for entry in tail.read_lines():
                new += self._handle(path, entry)
        classes = self.code.inventory()
        key = tuple((c["class"], c["file"]) for c in classes)
        if key != self._classes_key:
            if self._classes_key is not None:
                new.append({"type": "classes", "classes": [{"class": c["class"], "file": c["file"]} for c in classes]})
            self._classes_key = key
        if new:
            # State and message queue change together, so a page loaded at any
            # moment plus the messages after its index never counts anything twice.
            with self.lock:
                for m in new:
                    if m["type"] == "event":
                        self.events.append(m["event"])
                    elif m["type"] == "rename":
                        for ev in self.events:
                            if ev["agent"] == m["from"]:
                                ev["agent"] = m["to"]
                    m["i"] = len(self.messages)
                    self.messages.append(m)
                self.lock.notify_all()
        return len(new)

    def _handle(self, path, entry):
        out = []
        ts = entry.get("timestamp")
        pending = self.pending[path]
        for b in content_blocks(entry):
            if b.get("type") == "tool_use" and b.get("name") in READ_TOOLS | EDIT_TOOLS and ts:
                pending.setdefault(b.get("id"), (ts, b.get("name"), b.get("input") or {}))
            elif b.get("type") == "tool_result":
                call = pending.pop(b.get("tool_use_id"), None)
                if call:
                    outcome = "failed" if b.get("is_error") else "ok"
                    for ev in call_events(*call, outcome, self.labels[path], self.root, self.code, live=True):
                        if check_for_leaks([ev], "event"):
                            self.dropped += 1
                            continue
                        out.append({"type": "event", "event": ev})
        # A finished subagent: its result names its id and type.
        result = entry.get("toolUseResult")
        if path in self.sessions and isinstance(result, dict) and result.get("agentId"):
            out += self._rename(path, str(result.get("agentId")), result.get("agentType"))
        elif path in self.sessions:
            for b in content_blocks(entry):
                if b.get("type") == "tool_result":
                    text = b.get("content")
                    if isinstance(text, list):
                        text = " ".join(x.get("text", "") for x in text if isinstance(x, dict))
                    m = AGENT_ID_RE.search(str(text or ""))
                    if m:
                        out += self._rename(path, m.group(1), None)
        return out

    def _rename(self, main, agent_id, agent_type):
        if agent_id in self.renamed:
            return []
        sub = main.parent / main.name[:-6] / "subagents" / f"agent-{agent_id}.jsonl"
        if sub not in self.labels:
            self._discover()
        if sub not in self.labels:
            return []
        self.renamed.add(agent_id)
        kind = re.sub(r"[^A-Za-z0-9 _-]", "", str(agent_type or ""))[:40] or "Subagent"
        prefix = self._prefix(self.sessions.index(main) + 1)
        taken = set(self.labels.values())
        new = prefix + kind
        n = 2
        while new in taken:
            new = f"{prefix}{kind} {n}"
            n += 1
        old = self.labels[sub]
        if new == old:
            return []
        self.labels[sub] = new
        return [{"type": "rename", "from": old, "to": new}]

    def snapshot(self):
        with self.lock:
            return ([dict(e) for e in self.events],
                    [{"class": c["class"], "file": c["file"]} for c in self.code.inventory()],
                    len(self.messages), self.started, len(self.sessions))

    def run(self, stop: threading.Event):
        while not stop.is_set():
            try:
                self.poll()
            except Exception as e:  # keep watching whatever one bad line does
                print(f"fluor: skipped an unreadable update ({type(e).__name__})", file=sys.stderr)
            stop.wait(POLL_SECONDS)


# -------------------------------------------------------------------- server

def make_handler(session: LiveSession, render, project, port_ref):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _host_ok(self):
            host = (self.headers.get("Host") or "").lower()
            return host in {f"127.0.0.1:{port_ref[0]}", f"localhost:{port_ref[0]}"}

        def do_GET(self):
            if not self._host_ok():   # refuse DNS-rebinding style requests
                self.send_error(403)
                return
            url = urlparse(self.path)
            if url.path == "/":
                events, classes, since, started, n_sessions = session.snapshot()
                body = render(project, events, classes, n_sessions, False,
                              live={"since": since, "started": started}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            elif url.path == "/stream":
                self._stream(int((parse_qs(url.query).get("since") or ["0"])[0] or 0))
            else:
                self.send_error(404)

        def _stream(self, since):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            try:
                while True:
                    with session.lock:
                        if len(session.messages) <= since:
                            session.lock.wait(timeout=15)
                        batch = session.messages[since:]
                    if batch:
                        since += len(batch)
                        self.wfile.write(b"data: " + json.dumps(batch, ensure_ascii=False).encode("utf-8") + b"\n\n")
                    else:
                        self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                return

    return Handler


def serve(session: LiveSession, render, project, port=8787, open_browser=True):
    port_ref = [port]
    handler = make_handler(session, render, project, port_ref)
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    except OSError:
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)   # port taken: any free one
    httpd.daemon_threads = True
    port_ref[0] = httpd.server_address[1]
    url = f"http://127.0.0.1:{port_ref[0]}/"

    stop = threading.Event()
    watcher = threading.Thread(target=session.run, args=(stop,), daemon=True)
    watcher.start()
    events, _, _, _, n = session.snapshot()
    print(f"fluor: watching {n} session(s) of {project}, {len(events)} actions so far")
    print(f"fluor: live map at {url}  (Ctrl+C to stop)")
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        httpd.server_close()
        print("\nfluor: stopped")
