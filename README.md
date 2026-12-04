<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-wordmark-dark.svg">
    <img src="assets/logo-wordmark.svg" alt="fluor" width="330">
  </picture>
</p>

<p align="center">See which AI agents are working on which classes of a codebase, and how hard.</p>

![Replay of two weeks of agent activity on the class map: tiles light up in each agent's color as it reads or edits that class](assets/replay.gif)

The centrepiece is a **class map**: one tile per class, grouped by file. Each agent has its own color, and a tile's ring is shared among the agents working on that class, blending where two agents meet (red and blue meet through purple). Heavier work gives a thicker ring and a stronger glow, so a quick read is faint and a large edit stands out. A replay plays the activity back over time, flashing tiles as agents act on them (above, with simulated agents).

![The class map over the whole period](assets/class-map.png)

The dashboard also has an agent × class heatmap, activity per day, and per-agent and per-class tables (classes edited by 3+ agents are flagged as *Contested*).

## Contents

| Path | What it is |
| --- | --- |
| `shopcore/` | Example codebase: a small Python order-fulfilment service (18 classes across 7 files). |
| `tools/ingest_claude_logs.py` | Builds the data from **real** Claude Code session logs (see below). |
| `tests/` | Tests for the log ingester, on synthetic transcripts. |
| `assets/` | Logo and screenshot. |
| `tools/simulate_agent_log.py` | Reads the classes from `shopcore/` with Python's `ast` module and generates a **simulated** 14-day activity log for six agents. |
| `data/classes.json` | The class inventory (real, parsed from the source). |
| `data/agent_log.json` | The activity log (simulated, seed 42). |
| `dashboard/index.html` | The dashboard page. It runs inside a Claude Data dashboard artifact, which supplies `dash` and `d3`; it is not a standalone HTML page. |

## Activity weights

How much an action counts toward a tile's brightness:

| Action | Weight |
| --- | --- |
| read | 1 |
| test, review | 2 |
| edit | 3 + 1 per 10 lines changed |

## Real activity from Claude Code

`tools/ingest_claude_logs.py` builds the dashboard's data from your real Claude Code sessions. Claude Code keeps a transcript of every session in `~/.claude/projects/<project>/`, including one per subagent; each file an agent reads or edits is recorded there as a tool call. The script maps each `Read`, `Edit`, `MultiEdit` and `Write` to the classes it touched:

- a read of specific lines or an edit is matched to the class whose lines it falls in;
- a whole-file read or write counts for every class in the file;
- work on non-Python files, or outside any class, shows as a tile for the file itself.

```sh
python tools/ingest_claude_logs.py --root path/to/your/project
```

Output goes to `data/real/` (ignored by git). Pass `--logs` if your sessions ran from another folder, and `--exclude <folder>` to skip folders inside the project. Each session's main agent is labelled `Main` and subagents by their type (`Explore`, `general-purpose`, ...); with several sessions, labels are prefixed `S1 ·`, `S2 ·`, in start order.

### Privacy

Transcripts contain prompts, replies, file contents, command output, absolute paths and account identifiers. The script copies none of it. Every output row is built from a fixed allowlist: `ts`, `day`, `agent`, `class`, `file`, `action`, `lines_changed`, `outcome`.

- File paths are relative to `--root`; activity on files outside it is dropped.
- Agent labels are generic, never session or agent ids.
- Edit text and file contents are only used in memory, to find the edited class and count changed lines.
- Before writing, the output is scanned for absolute paths, e-mail addresses, your user name and long ids. If anything matches, nothing is written.

Class and file names of the analysed project do appear in the output: review them before sharing.

Not yet covered: test runs and reviews (they don't name a file), and languages other than Python for class matching.

## Simulated data

```sh
python tools/simulate_agent_log.py
```

Builds the sample data in `data/` from `shopcore/`. Requires Python 3.10+.

## Tests

```sh
python -m unittest discover tests
```
