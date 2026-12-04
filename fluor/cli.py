"""fluor command line: build the class map for a project and open it.

  fluor                      the project in the current folder
  fluor --root ~/code/app    another project
  fluor --demo               the simulated sample data, no sessions needed
  fluor --watch              follow the current session live

Writes one self-contained HTML file (no network, no account) to your temp
folder, never inside the project, and opens it in your browser. With --watch
it serves the page on 127.0.0.1 instead and updates it as agents work.
"""
import argparse
import html
import json
import re
import sys
import tempfile
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .ingest import IngestError, build

PKG = Path(__file__).resolve().parent
DEMO_DATA = PKG.parent / "data"


def load_demo():
    try:
        events = json.loads((DEMO_DATA / "agent_log.json").read_text(encoding="utf-8"))["rows"]
        classes = json.loads((DEMO_DATA / "classes.json").read_text(encoding="utf-8"))["rows"]
    except OSError:
        raise IngestError("The sample data ships with the fluor repository: run --demo from a clone of it.")
    return events, classes, 0


def render(project, events, classes, sessions, demo, live=None):
    payload = {
        "project": project,
        "version": __version__,
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sessions": sessions,
        "demo": demo,
        "live": live,
        "events": events,
        "classes": [{"class": c["class"], "file": c["file"]} for c in classes],
    }
    # '<' escaped so no value can close the <script> tag the data sits in.
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    page = (PKG / "template.html").read_text(encoding="utf-8")
    return page.replace("__FLUOR_TITLE__", html.escape(project)).replace("__FLUOR_DATA__", data)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fluor", description="See which AI agents work on which classes of a codebase, and how hard.")
    ap.add_argument("--root", default=".", help="the project the agents worked on (default: current folder)")
    ap.add_argument("--logs", action="append", help="Claude Code log folder(s) for the project, if not the default one")
    ap.add_argument("--exclude", action="append", default=[], help="folder name to skip inside the project (repeatable)")
    ap.add_argument("--out", help="where to write the HTML page (default: your temp folder)")
    ap.add_argument("--no-open", action="store_true", help="write the page without opening a browser")
    ap.add_argument("--demo", action="store_true", help="show the simulated sample data instead of your sessions")
    ap.add_argument("--watch", action="store_true", help="follow the current session live, with stats updating as agents work")
    ap.add_argument("--all-sessions", action="store_true", help="with --watch: include every past session, not just the latest")
    ap.add_argument("--port", type=int, default=8787, help="with --watch: local port (default 8787, any free one if taken)")
    ap.add_argument("--version", action="version", version=f"fluor {__version__}")
    args = ap.parse_args(argv)

    if args.watch:
        from .live import LiveSession, serve
        root = Path(args.root).expanduser().resolve()
        try:
            session = LiveSession(root, args.logs, args.exclude, all_sessions=args.all_sessions)
        except IngestError as e:
            sys.exit(f"fluor: {e}")
        serve(session, render, root.name or "project", port=args.port, open_browser=not args.no_open)
        return

    try:
        if args.demo:
            project = "shopcore"
            events, classes, sessions = load_demo()
        else:
            root = Path(args.root).expanduser().resolve()
            project = root.name or "project"
            events, classes, sessions = build(root, args.logs, args.exclude)
    except IngestError as e:
        sys.exit(f"fluor: {e}")

    safe = re.sub(r"[^A-Za-z0-9_.-]", "-", project)[:60] or "project"
    out = Path(args.out).expanduser() if args.out else Path(tempfile.gettempdir()) / "fluor" / f"{safe}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(project, events, classes, sessions, args.demo), encoding="utf-8")

    agents = len({e["agent"] for e in events})
    print(f"fluor: {len(events)} actions by {agents} agent(s) on {len({e['class'] for e in events})} classes/files"
          + (f" from {sessions} session(s)" if sessions else " (sample data)"))
    print(f"fluor: wrote {out}")
    if not args.no_open:
        webbrowser.open(out.resolve().as_uri())


if __name__ == "__main__":
    main()
