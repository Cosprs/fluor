<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-wordmark-dark.svg">
    <img src="assets/logo-wordmark.svg" alt="fluor" width="330">
  </picture>
</p>

<p align="center">See which AI agents are working on which classes of a codebase, and how hard.</p>

<p align="center"><a href="https://cosprs.github.io/fluor/"><b>Try the live demo</b></a> · nothing to install</p>

![Replay of two weeks of agent activity on the class map: tiles light up in each agent's color as it reads or edits that class](assets/replay.gif)

The centrepiece is a **class map**: one tile per class, grouped by file. Each agent has its own color, and a tile's ring is shared among the agents working on that class, blending where two agents meet (violet and cyan meet through blue). Heavier work gives a thicker ring and a stronger glow, so a quick read is faint and a large edit stands out. A replay plays the activity back over time, flashing tiles as agents act on them (above, with simulated agents).

## Quick start

Requires Python 3.10+, nothing else.

```sh
git clone https://github.com/Cosprs/fluor
pip install -e fluor
```

Then, from a project you have used Claude Code in:

```sh
fluor
```

fluor reads that project's Claude Code sessions, builds the class map and opens it in your browser. The page is a single HTML file written to your temp folder (never inside your project). It works offline and sends nothing anywhere.

```sh
fluor --root ~/code/app       # another project
fluor --demo                  # the simulated sample above, no sessions needed
fluor --out map.html --no-open
```

Add `?at=0` to `?at=1000` to the page's address to open the replay on a given moment (`?at=500` is halfway), for example to share it.

Without installing, `python -m fluor` from the clone does the same.

### Live

```sh
fluor --watch
```

Follows the project's current Claude Code session as it happens. Each read or edit lights up its tile in the agent's color within about a second, the glow fading over a minute or two, while the ring keeps the whole session's history. Subagents appear as they start (named by their type, such as `Explore`, once they finish), and new sessions started in the project join the map.

Under the map, the session stats update in real time: total interactions this session, reads, edits, lines changed, classes touched and failures; a per-agent breakdown; the pace of the session; the most worked-on classes; and a feed of the latest actions.

![Session stats updating live while a main agent and two subagents work](assets/live-stats.gif)

Open the page at `#stats` (for example `http://127.0.0.1:8787/#stats`) to land straight on them.

The page is served on `127.0.0.1` only (port 8787, or any free one; `--port` to choose) and refuses requests addressed to any other host. `--all-sessions` includes the project's past sessions too. Stop with Ctrl+C.

## How it reads your sessions

Claude Code keeps a transcript of every session in `~/.claude/projects/<project>/`, including one per subagent; each file an agent reads or edits is recorded there as a tool call. fluor maps each `Read`, `Edit`, `MultiEdit` and `Write` to the classes it touched:

- a read of specific lines or an edit is matched to the class whose lines it falls in;
- a whole-file read or write counts for every class in the file;
- work on non-Python files, or outside any class, shows as a tile for the file itself.

Each session's main agent is labelled `Main` and subagents by their type (`Explore`, `general-purpose`, ...); with several sessions, labels are prefixed `S1 ·`, `S2 ·`, in start order. Pass `--logs` if your sessions ran from another folder, and `--exclude <folder>` to skip folders inside the project.

How much an action counts toward a tile's ring and glow:

| Action | Weight |
| --- | --- |
| read | 1 |
| test, review | 2 |
| edit | 3 + 1 per 10 lines changed |

Not yet covered: test runs and reviews in real sessions (they don't name a file), and languages other than Python for class matching.

### Privacy

Transcripts contain prompts, replies, file contents, command output, absolute paths and account identifiers. fluor copies none of it. Every row it keeps is built from a fixed allowlist: `ts`, `day`, `agent`, `class`, `file`, `action`, `lines_changed`, `outcome`.

- File paths are relative to the project root; activity on files outside it is dropped.
- Agent labels are generic, never session or agent ids.
- Edit text and file contents are only used in memory, to find the edited class and count changed lines.
- Before anything is written, the data is scanned for absolute paths, e-mail addresses, your user name and long ids. If anything matches, nothing is written. In live mode each action is checked the same way before it reaches the page.

Class and file names of the analysed project do appear in the page: review them before sharing it.

## Contents

| Path | What it is |
| --- | --- |
| `fluor/` | The `fluor` command: log ingestion (`ingest.py`), live mode (`live.py`), the page (`template.html`) and the CLI. |
| `tests/` | Tests for ingestion, privacy, the page and live mode, on synthetic transcripts. |
| `shopcore/` | Example codebase: a small Python order-fulfilment service (18 classes across 7 files). |
| `tools/simulate_agent_log.py` | Generates the **simulated** 14-day activity log for six agents on `shopcore/`. |
| `data/` | The sample data: class inventory (parsed from `shopcore/`) and simulated activity. |
| `dashboard/index.html` | A richer dashboard (heatmap, daily activity, tables, *Contested* classes) that runs inside a Claude Data artifact; not standalone. `python -m fluor.ingest` writes its two data files. |
| `assets/` | Logo, replay GIF and live stats GIF. |
| `docs/` | The online demo (GitHub Pages), built with `python -m fluor --demo --out docs/index.html --no-open`. |

## Tests

```sh
python -m unittest discover tests
```
