"""Reproducibility check: with the fixed seed, retraining must give the same metrics.

Trains twice (nothing is saved) and compares every number in the metrics against each other and against the saved
metrics.json. Exit code 1 when anything differs by more than 1e-9. Takes a few minutes.  Run: make repro
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_settings
from app.ml.train import run_training

SKIP = {"trained_at", "model_version", "base_model_version"}  # date-stamped, not model quality


def flatten(x, prefix=""):
    if isinstance(x, dict):
        for k, v in x.items():
            if k not in SKIP:
                yield from flatten(v, f"{prefix}/{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from flatten(v, f"{prefix}[{i}]")
    elif isinstance(x, (int, float, str, bool)) or x is None:
        yield prefix, x


def diff(a, b, tol=1e-9):
    fa, fb = dict(flatten(a)), dict(flatten(b))
    bad = [k for k in fa.keys() | fb.keys() if k not in fa or k not in fb]
    for k in fa.keys() & fb.keys():
        x, y = fa[k], fb[k]
        same = abs(x - y) <= tol if isinstance(x, (int, float)) and isinstance(y, (int, float)) else x == y
        if not same:
            bad.append(k)
    return len(fa), sorted(bad)


def main() -> int:
    seed = get_settings().random_seed
    saved = json.loads((get_settings().artifacts_dir / "metrics.json").read_text())
    print(f"seed {seed}: training twice (nothing is saved) ...")
    runs = [
        json.loads(
            json.dumps(
                run_training(quiet=True, save=False),
                default=lambda o: o.item() if hasattr(o, "item") else str(o),
            )
        )
        for _ in range(2)
    ]
    ok = True
    for label, a, b in (
        ("run 1 vs run 2", runs[0], runs[1]),
        ("run 1 vs saved metrics.json", runs[0], saved),
    ):
        n, bad = diff(a, b)
        print(f"{label}: compared {n:,} values -> {'IDENTICAL' if not bad else f'{len(bad)} DIFFER'}")
        for k in bad[:10]:
            print("   differs:", k)
        ok &= not bad
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
