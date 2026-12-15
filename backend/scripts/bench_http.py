"""Measure API latency over real HTTP (a running server, keep-alive connection), not in-process.

Usage: python backend/scripts/bench_http.py [--url http://127.0.0.1:8000] [--n 60]
Logs in with ANALYST_USERNAME / ANALYST_PASSWORD from .env, warms each endpoint up, then times `n` calls.
"""

import argparse
import statistics
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_settings

CASES = [
    ("GET /claims (page 1, 50 rows)", "/api/claims", {"page_size": 50}),
    ("GET /claims risk=High", "/api/claims", {"risk_band": "High", "page_size": 50}),
    (
        "GET /claims sorted by hybrid score",
        "/api/claims",
        {"sort": "hybrid_score", "order": "desc", "page_size": 50},
    ),
    ("GET /claims search", "/api/claims", {"q": "DEMO-CLM-0115", "page_size": 50}),
    ("GET /claims/{id}", "/api/claims/DEMO-CLM-011549", None),
    ("GET /overview", "/api/overview", None),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--budget-ms", type=float, default=200.0)
    a = ap.parse_args()
    s = get_settings()
    with httpx.Client(base_url=a.url, timeout=30) as c:
        r = c.post("/api/auth/login", json={"username": s.analyst_username, "password": s.analyst_password})
        r.raise_for_status()
        c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        print(
            f"{a.url}  n={a.n} per endpoint, one keep-alive connection, client and server on the same machine\n"
        )
        print(f"{'endpoint':42s}{'p50 ms':>9s}{'p95 ms':>9s}{'max ms':>9s}  status")
        worst = 0.0
        for name, path, params in CASES:
            for _ in range(5):  # warm-up
                c.get(path, params=params).raise_for_status()
            ms = []
            for _ in range(a.n):
                t = time.perf_counter()
                resp = c.get(path, params=params)
                ms.append((time.perf_counter() - t) * 1000)
                resp.raise_for_status()
            ms.sort()
            p95 = ms[int(0.95 * (len(ms) - 1))]
            worst = max(worst, p95)
            print(
                f"{name:42s}{statistics.median(ms):9.1f}{p95:9.1f}{ms[-1]:9.1f}  {'ok' if p95 <= a.budget_ms else 'OVER BUDGET'}"
            )
    print(f"\nworst p95 {worst:.1f} ms (budget {a.budget_ms:.0f} ms)")
    return 0 if worst <= a.budget_ms else 1


if __name__ == "__main__":
    sys.exit(main())
