"""Build fluor's data files from real Claude Code session logs.

Claude Code keeps one JSONL transcript per session under
~/.claude/projects/<encoded project path>/, plus one per subagent in
<session>/subagents/. Every file an agent reads or edits is recorded there as a
structured tool call (Read, Edit, MultiEdit, Write). This script turns those
calls into the same two files the dashboard reads:

  classes.json   - every class in the analysed project (Python, via ast), plus
                   one file-level entry for each other file agents touched
  agent_log.json - one event per agent action on a class

PRIVACY
The transcripts also hold prompts, model replies, file contents, command output,
absolute paths, account and session identifiers. None of that is copied out.
Each output row is built from an allowlist of fields only:

  ts, day, agent, class, file, action, lines_changed, outcome

- `file` is a path relative to the project root; actions on files outside the
  root are dropped, never written.
- `agent` is a generic label ("Main", "Explore", "S2 · Main", ...), never an id.
- Edit text and file contents are used in memory to locate the edited class and
  count changed lines, then discarded.
- Before writing, the output is scanned for absolute paths, e-mail addresses,
  user names and long hex ids; if any is found nothing is written.

Most people want `fluor --root <project>`, which builds and opens the map.
This module alone writes the two JSON files, for the Claude artifact dashboard:
  python -m fluor.ingest --root C:/path/to/project
  python -m fluor.ingest --root ~/code/app --logs ~/.claude/projects/<dir>

Output goes to data/real/ by default, which .gitignore keeps out of git: what
your agents worked on is yours to decide to publish.
"""
import argparse
import ast
import difflib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ALLOWED_EVENT_FIELDS = ("ts", "day", "agent", "class", "file", "action", "lines_changed", "outcome")
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".idea", ".vs"}
READ_TOOLS = {"Read"}
EDIT_TOOLS = {"Edit", "MultiEdit", "Write"}
AGENT_TOOLS = {"Agent", "Task"}


# ---------------------------------------------------------------- paths

def long_path(p: Path) -> str:
    """Windows refuses paths over 260 characters unless prefixed with \\\\?\\."""
    s = str(p.resolve())
    if os.name == "nt" and not s.startswith("\\\\?\\"):
        s = "\\\\?\\" + s
    return s


def encode_project_dir(root: Path) -> str:
    """Claude Code names a project's log folder after its path, with every
    character that is not a letter or digit replaced by '-'."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(root.resolve()))


def default_log_dir(root: Path) -> Path:
    return Path.home() / ".claude" / "projects" / encode_project_dir(root)


def relative_to_root(raw: str, root: Path):
    """Return the file's path relative to root with '/' separators, or None
    when it is outside root (those actions are dropped)."""
    if not raw:
        return None
    try:
        p = Path(raw)
        if not p.is_absolute():
            return None
        rel = p.resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return None
    if any(part in SKIP_DIRS for part in rel.parts):
        return None
    return rel.as_posix()


# ---------------------------------------------------------------- code map

def classes_in_source(text: str):
    """(name, first line, last line, methods, bases) for top-level and nested classes."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            methods = sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in node.body)
            bases = ", ".join(ast.unparse(b) for b in node.bases) or "-"
            out.append((node.name, node.lineno, node.end_lineno or node.lineno, methods, bases))
    return out


def read_text(path: Path):
    try:
        with open(long_path(path), encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def scan_project(root: Path):
    """Class inventory of every Python file under root: {rel_file: [class dicts]}."""
    found = {}
    for dirpath, dirnames, filenames in os.walk(long_path(root)):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if not fn.endswith(".py"):
                continue
            full = Path(dirpath.replace("\\\\?\\", "")) / fn
            rel = relative_to_root(str(full), root)
            text = read_text(full)
            if rel is None or text is None:
                continue
            found[rel] = [
                {"class": name, "file": rel, "line": a, "loc": b - a + 1, "methods": m, "bases": bases}
                for name, a, b, m, bases in classes_in_source(text)
            ]
    return found


class CodeMap:
    """Maps (file, line range) to class names, and gives every class a unique name."""

    def __init__(self, root: Path):
        self.root = root
        self.by_file = scan_project(root)
        self.extra_files = {}  # non-Python or class-less files agents touched
        counts = {}
        for rows in self.by_file.values():
            for r in rows:
                counts[r["class"]] = counts.get(r["class"], 0) + 1
        # Same class name in two files: qualify it with the file name.
        for rows in self.by_file.values():
            for r in rows:
                if counts[r["class"]] > 1:
                    r["class"] = f'{r["class"]} ({Path(r["file"]).name})'

    def refresh_file(self, rel: str):
        """Re-parse one Python file after an agent changed it (live mode)."""
        if not rel.endswith(".py"):
            return
        text = read_text(self.root / rel)
        if text is None:
            return
        taken = {r["class"] for f, rows in self.by_file.items() if f != rel for r in rows}
        rows = []
        for name, a, b, m, bases in classes_in_source(text):
            label = name if name not in taken else f"{name} ({Path(rel).name})"
            rows.append({"class": label, "file": rel, "line": a, "loc": b - a + 1, "methods": m, "bases": bases})
        # A file-level tile, once created, stays: earlier events still point at it.
        self.by_file[rel] = rows

    def file_entry(self, rel: str) -> str:
        """A tile for work that maps to no class: the file itself."""
        if rel not in self.extra_files:
            name = Path(rel).name
            taken = {r["class"] for rows in self.by_file.values() for r in rows} | set(self.extra_files.values())
            self.extra_files[rel] = name if name not in taken else rel
        return self.extra_files[rel]

    def classes_for_lines(self, rel: str, start: int, end: int):
        rows = self.by_file.get(rel, [])
        hit = [r["class"] for r in rows if r["line"] <= end and r["line"] + r["loc"] - 1 >= start]
        if hit:
            # Innermost classes only: drop a class whose whole range contains another hit.
            spans = {r["class"]: (r["line"], r["line"] + r["loc"] - 1) for r in rows if r["class"] in hit}
            inner = [c for c in hit if not any(o != c and spans[c][0] <= spans[o][0] and spans[o][1] <= spans[c][1] for o in hit)]
            return inner or hit
        return [self.file_entry(rel)]

    def all_classes(self, rel: str):
        rows = self.by_file.get(rel, [])
        return [(r["class"], r["loc"]) for r in rows] or [(self.file_entry(rel), None)]

    def inventory(self):
        rows = [r for rs in self.by_file.values() for r in rs]
        for rel, name in self.extra_files.items():
            rows.append({"class": name, "file": rel, "line": 1, "loc": None, "methods": 0, "bases": "file"})
        return sorted(rows, key=lambda r: (r["file"], r["line"]))


def line_range_of(snippet: str, text: str):
    """Lines (1-based, inclusive) where snippet sits in text, or None."""
    if not snippet or not text:
        return None
    i = text.find(snippet)
    if i < 0:
        return None
    start = text.count("\n", 0, i) + 1
    return start, start + snippet.count("\n")


def changed_lines(old: str, new: str) -> int:
    diff = difflib.ndiff((old or "").splitlines(), (new or "").splitlines())
    added = removed = 0
    for d in diff:
        if d.startswith("+ "):
            added += 1
        elif d.startswith("- "):
            removed += 1
    return max(added, removed, 1)


# ---------------------------------------------------------------- logs

def iter_jsonl(path: Path):
    try:
        with open(long_path(path), encoding="utf-8") as f:
            for line in f:
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue
    except OSError:
        return


def content_blocks(entry):
    # Only real conversation turns: transcripts also hold internal records that
    # repeat the same tool calls without a timestamp.
    if entry.get("type") not in ("assistant", "user"):
        return []
    msg = entry.get("message")
    if isinstance(msg, dict) and isinstance(msg.get("content"), list):
        return [b for b in msg["content"] if isinstance(b, dict)]
    return []


def find_sessions(log_dirs):
    """[(main transcript, [subagent transcripts])], oldest first."""
    sessions = []
    for d in log_dirs:
        if not os.path.isdir(long_path(d)):
            continue
        for fn in os.listdir(long_path(d)):
            if not fn.endswith(".jsonl"):
                continue
            main = d / fn
            sub_dir = d / fn[:-6] / "subagents"
            subs = []
            if os.path.isdir(long_path(sub_dir)):
                subs = [sub_dir / s for s in os.listdir(long_path(sub_dir)) if s.endswith(".jsonl")]
            first = next((e.get("timestamp") for e in iter_jsonl(main) if e.get("timestamp")), "")
            sessions.append((first, main, subs))
    sessions.sort(key=lambda s: s[0])
    return [(m, s) for _, m, s in sessions]


AGENT_ID_RE = re.compile(r"agentId:\s*([0-9a-f]{6,})")


def subagent_types(main_path: Path):
    """Map subagent id -> subagent type (e.g. 'Explore'), read from the parent's
    Agent tool calls. Only the type is kept; descriptions and prompts are not."""
    types_by_call = {}
    out = {}
    for e in iter_jsonl(main_path):
        for b in content_blocks(e):
            if b.get("type") == "tool_use" and b.get("name") in AGENT_TOOLS:
                t = (b.get("input") or {}).get("subagent_type") or "Subagent"
                types_by_call[b.get("id")] = re.sub(r"[^A-Za-z0-9 _-]", "", str(t))[:40] or "Subagent"
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in types_by_call:
                text = b.get("content")
                if isinstance(text, list):
                    text = " ".join(x.get("text", "") for x in text if isinstance(x, dict))
                m = AGENT_ID_RE.search(str(text or ""))
                if m:
                    out[m.group(1)] = types_by_call[b["tool_use_id"]]
    return out


def events_from_transcript(path: Path, agent: str, root: Path, code: CodeMap):
    """Yield allowlisted event dicts for one transcript."""
    calls = {}      # tool_use id -> (ts, name, input)
    errors = set()  # tool_use ids whose result was an error
    for e in iter_jsonl(path):
        ts = e.get("timestamp")
        for b in content_blocks(e):
            if b.get("type") == "tool_use" and b.get("name") in READ_TOOLS | EDIT_TOOLS and ts:
                calls.setdefault(b.get("id"), (ts, b.get("name"), b.get("input") or {}))
            elif b.get("type") == "tool_result" and b.get("is_error"):
                errors.add(b.get("tool_use_id"))

    for call_id, (ts, name, inp) in calls.items():
        yield from call_events(ts, name, inp, "failed" if call_id in errors else "ok", agent, root, code)


def call_events(ts, name, inp, outcome, agent, root: Path, code: CodeMap, live=False):
    """Allowlisted events for one Read/Edit/MultiEdit/Write call. With live=True the
    edited file is re-parsed first, so a class an agent just added is matched."""
    rel = relative_to_root(str(inp.get("file_path", "")), root)
    if rel is None or not ts:
        return
    if live and name in EDIT_TOOLS:
        code.refresh_file(rel)
    current = read_text(root / rel)

    if name == "Read":
        off = inp.get("offset")
        lim = inp.get("limit")
        if isinstance(off, int) and isinstance(lim, int):
            targets = [(c, 0) for c in code.classes_for_lines(rel, off, off + lim - 1)]
        else:
            targets = [(c, 0) for c, _ in code.all_classes(rel)]
        for c, n in targets:
            yield make_event(ts, agent, c, rel, "read", n, outcome)

    elif name == "Write":
        written = inp.get("content") or ""
        classes = classes_in_source(written) if rel.endswith(".py") else []
        if classes:
            names = {r["class"]: r["class"] for rows in code.by_file.values() for r in rows if r["file"] == rel}
            for cname, a, b, _, _ in classes:
                qualified = next((q for q in names if q == cname or q.startswith(cname + " (")), None)
                yield make_event(ts, agent, qualified or code.file_entry(rel), rel, "edit", b - a + 1, outcome)
        else:
            yield make_event(ts, agent, code.file_entry(rel), rel, "edit", max(1, written.count("\n") + 1), outcome)

    else:  # Edit / MultiEdit
        edits = inp.get("edits") if name == "MultiEdit" else [inp]
        for ed in edits or []:
            if not isinstance(ed, dict):
                continue
            old, new = ed.get("old_string") or "", ed.get("new_string") or ""
            n = changed_lines(old, new)
            span = None if ed.get("replace_all") else line_range_of(new, current)
            targets = code.classes_for_lines(rel, *span) if span else [code.file_entry(rel)]
            for c in targets:
                yield make_event(ts, agent, c, rel, "edit", n, outcome)


def make_event(ts, agent, cls, rel, action, lines, outcome):
    t = datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone(timezone.utc)
    row = {
        "ts": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "day": t.strftime("%Y-%m-%d"),
        "agent": agent,
        "class": cls,
        "file": rel,
        "action": action,
        "lines_changed": int(lines),
        "outcome": outcome,
    }
    return {k: row[k] for k in ALLOWED_EVENT_FIELDS}


# ---------------------------------------------------------------- leak check

def leak_patterns():
    pats = [
        re.compile(r"[A-Za-z]:[\\/]"),                       # Windows absolute path
        re.compile(r"(^|[\s\"'])/(home|Users|root|var|tmp|mnt)/"),  # POSIX absolute path
        re.compile(r"\\\\\?\\"),                              # long-path prefix
        re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),              # e-mail address
        re.compile(r"\b[0-9a-f]{16,}\b"),                     # long hex ids (sessions, agents)
        re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"),  # UUIDs
    ]
    for name in {os.environ.get("USERNAME"), os.environ.get("USER"), Path.home().name}:
        if name and len(name) >= 3:
            pats.append(re.compile(re.escape(name), re.IGNORECASE))
    return pats


def check_for_leaks(rows, label):
    pats = leak_patterns()
    for i, row in enumerate(rows):
        for k, v in row.items():
            if not isinstance(v, str):
                continue
            for p in pats:
                if p.search(v):
                    return f"{label} row {i}, field '{k}' matches a sensitive pattern ({p.pattern})"
    return None


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", required=True, help="the project the agents worked on")
    ap.add_argument("--logs", action="append", help="Claude Code log folder(s) for that project (default: derived from --root)")
    ap.add_argument("--out", default="data/real", help="output folder (default: data/real, ignored by git)")
    ap.add_argument("--exclude", action="append", default=[], help="folder name to skip inside the project (repeatable)")
    args = ap.parse_args()

    try:
        events, inventory, n_sessions = build(args.root, args.logs, args.exclude)
    except IngestError as e:
        sys.exit(str(e))

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    code_meta = {"label": "fluor/ingest.py", "value": Path(__file__).read_text(encoding="utf-8"), "type": "code", "lang": "python"}
    (out / "classes.json").write_text(json.dumps({
        "rows": inventory,
        "meta": [code_meta, {"label": "Input", "value": "Project source, parsed with ast"}],
    }, indent=0), encoding="utf-8")
    (out / "agent_log.json").write_text(json.dumps({
        "rows": events,
        "meta": [code_meta, {"label": "Input", "value": f"{n_sessions} Claude Code session(s), read and edit tool calls only"}],
    }, separators=(",", ":")), encoding="utf-8")

    agents = sorted({e["agent"] for e in events})
    print(f"{n_sessions} session(s), {len(agents)} agent(s), {len(events)} events, "
          f"{len(inventory)} classes/files -> {out.as_posix()}/")


class IngestError(Exception):
    pass


def build(root, logs=None, exclude=()):
    """Read the sessions for `root` and return (events, inventory, number of sessions).
    Raises IngestError when nothing can be read or the output fails the leak check."""
    SKIP_DIRS.update(exclude or ())
    root = Path(os.path.expanduser(str(root))).resolve()
    if not root.is_dir():
        raise IngestError("--root is not a folder")
    log_dirs = [Path(os.path.expanduser(p)) for p in (logs or [])] or [default_log_dir(root)]
    sessions = find_sessions(log_dirs)
    if not sessions:
        raise IngestError("No Claude Code sessions found for this project. "
                          "Run fluor from the folder you started Claude Code in, or pass the log folder with --logs.")

    code = CodeMap(root)
    events = []
    many = len(sessions) > 1
    for i, (main_path, subs) in enumerate(sessions, start=1):
        prefix = f"S{i} · " if many else ""
        events += list(events_from_transcript(main_path, prefix + "Main", root, code))
        types = subagent_types(main_path)
        seen = {}
        for sub in sorted(subs):
            sub_id = sub.stem.replace("agent-", "")
            kind = types.get(sub_id, "Subagent")
            seen[kind] = seen.get(kind, 0) + 1
            label = kind if seen[kind] == 1 else f"{kind} {seen[kind]}"
            events += list(events_from_transcript(sub, prefix + label, root, code))
    events.sort(key=lambda r: r["ts"])
    inventory = code.inventory()

    for rows, label in ((events, "agent_log"), (inventory, "classes")):
        problem = check_for_leaks(rows, label)
        if problem:
            raise IngestError(f"Nothing written: {problem}. Review the input before publishing.")
    return events, inventory, len(sessions)


if __name__ == "__main__":
    main()
