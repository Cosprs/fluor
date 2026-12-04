"""Build the dashboard's two data files from the shopcore codebase.

1. classes.json  - every class in shopcore/, found with Python's ast module
                   (file, line span, method count). This part is real.
2. agent_log.json - a SIMULATED activity log of six AI agents reading,
                   editing, testing and reviewing those classes over 14 days.
                   Each agent has a role-based affinity for certain classes;
                   a fixed random seed makes the output reproducible.

Usage: python tools/simulate_agent_log.py  (run from the project root)
"""
import ast
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "shopcore"
OUT = ROOT / "data"
SEED = 42
DAYS = 14
END = datetime(2026, 12, 3, 23, 59, tzinfo=timezone.utc)


def scan_classes():
    classes = []
    for path in sorted(SRC.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                methods = [n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
                bases = [ast.unparse(b) for b in node.bases]
                classes.append({
                    "class": node.name,
                    "file": f"shopcore/{path.name}",
                    "line": node.lineno,
                    "loc": node.end_lineno - node.lineno + 1,
                    "methods": len(methods),
                    "bases": ", ".join(bases) or "-",
                })
    return classes


# Role -> (weight per class, action mix). Unlisted classes get weight 1.
AGENTS = {
    "Planner":   ({"CheckoutService": 6, "Order": 5, "Cart": 3, "PaymentGateway": 3},
                  {"read": 0.85, "review": 0.15}),
    "Coder":     ({"CheckoutService": 9, "PricingEngine": 8, "Cart": 6, "InventoryRepository": 6,
                   "ShippingCalculator": 4, "FakeGateway": 3},
                  {"read": 0.35, "edit": 0.55, "test": 0.10}),
    "Tester":    ({"FakeGateway": 8, "CheckoutService": 7, "InventoryRepository": 6, "PricingEngine": 5,
                   "OutOfStockError": 4, "CheckoutError": 4},
                  {"read": 0.25, "test": 0.65, "edit": 0.10}),
    "Reviewer":  ({"CheckoutService": 7, "PricingEngine": 6, "InventoryRepository": 4, "Cart": 4},
                  {"read": 0.30, "review": 0.70}),
    "DocWriter": ({"EmailTemplate": 6, "NotificationService": 6, "Order": 4, "Customer": 4, "Product": 3},
                  {"read": 0.55, "edit": 0.45}),
    "SecAuditor": ({"PaymentGateway": 9, "FakeGateway": 8, "PaymentResult": 5, "Customer": 5,
                    "CheckoutService": 4},
                   {"read": 0.60, "review": 0.40}),
}
EVENTS_PER_DAY = {"Planner": 6, "Coder": 22, "Tester": 18, "Reviewer": 10, "DocWriter": 7, "SecAuditor": 6}


def pick(rng, weights: dict):
    keys = list(weights)
    return rng.choices(keys, weights=[weights[k] for k in keys])[0]


def simulate(classes):
    rng = random.Random(SEED)
    by_name = {c["class"]: c for c in classes}
    rows = []
    for d in range(DAYS):
        day = (END - timedelta(days=DAYS - 1 - d)).replace(hour=0, minute=0)
        ramp = 0.6 + 0.8 * d / (DAYS - 1)  # activity grows over the sprint
        for agent, (aff, mix) in AGENTS.items():
            n = max(1, round(rng.gauss(EVENTS_PER_DAY[agent] * ramp, 3)))
            weights = {c: aff.get(c, 1) for c in by_name}
            for _ in range(n):
                cls = pick(rng, weights)
                action = pick(rng, mix)
                ts = day + timedelta(minutes=rng.randint(0, 24 * 60 - 1))
                lines = rng.randint(2, 60) if action == "edit" else 0
                fail_p = {"test": 0.18, "edit": 0.06}.get(action, 0.0)
                if cls in ("CheckoutService", "InventoryRepository"):
                    fail_p *= 1.6  # the concurrency-heavy classes break more often
                rows.append({
                    "ts": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "day": ts.strftime("%Y-%m-%d"),
                    "agent": agent,
                    "class": cls,
                    "file": by_name[cls]["file"],
                    "action": action,
                    "lines_changed": lines,
                    "outcome": "failed" if rng.random() < fail_p else "ok",
                })
    rows.sort(key=lambda r: r["ts"])
    return rows


def main():
    OUT.mkdir(exist_ok=True)
    code = Path(__file__).read_text(encoding="utf-8")
    classes = scan_classes()
    log = simulate(classes)
    meta_code = {"label": "simulate_agent_log.py", "value": code, "type": "code", "lang": "python"}
    (OUT / "classes.json").write_text(json.dumps({
        "rows": classes,
        "meta": [meta_code, {"label": "Input", "value": "shopcore/*.py (parsed with ast)"}],
    }, indent=0), encoding="utf-8")
    (OUT / "agent_log.json").write_text(json.dumps({
        "rows": log,
        "meta": [meta_code, {"label": "Input", "value": f"classes.json, seed {SEED}, {DAYS} days to {END:%Y-%m-%d}"},
                 {"label": "Note", "value": "Simulated: no real agents produced these events."}],
    }, separators=(",", ":")), encoding="utf-8")
    print(f"{len(classes)} classes, {len(log)} events")


if __name__ == "__main__":
    main()
