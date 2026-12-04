# fluor

A dashboard that shows which AI agents are working on which classes of a codebase, and how hard.

The centrepiece is a **class map**: one tile per class, grouped by file. Each agent has its own color, and a tile's ring is shared among the agents working on that class, blending where two agents meet (red and blue meet through purple). Heavier work gives a brighter, thicker ring and a stronger glow, so a quick read is faint and a large edit stands out. A replay plays the activity back over time, flashing tiles as agents act on them.

The dashboard also has an agent × class heatmap, activity per day, and per-agent and per-class tables (classes edited by 3+ agents are flagged as *Contested*).

## Contents

| Path | What it is |
| --- | --- |
| `shopcore/` | Example codebase: a small Python order-fulfilment service (18 classes across 7 files). |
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

## Regenerating the data

```sh
python tools/simulate_agent_log.py
```

Requires Python 3.10+. Output is written to `data/`. To use real agent activity, write a log with the same fields (`ts`, `day`, `agent`, `class`, `file`, `action`, `lines_changed`, `outcome`) in place of `data/agent_log.json`.
