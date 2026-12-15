"""Why does validation PR-AUC move so much with the ML weight while the holdout barely does?

Re-scores the validation period with the SAVED main model (no retraining) and reports:
  1. size of the validation set and how many frauds it has,
  2. tied scores (does the percentile scale create ties that distort average precision?),
  3. where the PR-AUC comes from (precision in the top k, and the PR-AUC with the duplicate-flagged claims removed),
  4. bootstrap intervals for the 1.0 vs 0.9 difference,
  5. duplicate / ring-doctor fraud rates in train, validation and holdout.
The answer key is read through evaluate.holdout_labels (the only allowed route). Run: python backend/scripts/explain_val_holdout_gap.py
"""

import sys
from pathlib import Path

import duckdb
import joblib
import numpy as np
import xgboost as xgb
from sklearn.metrics import average_precision_score as AP

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_settings
from app.ml import evaluate as E
from app.ml import features as F
from app.ml import rules as R
from app.ml.train import SPLIT_DATE, hybrid_score, ml_percentile


def main(seed: int = 1, boots: int = 500) -> dict:
    s = get_settings()
    con = duckdb.connect(str(s.duckdb_path), read_only=True)
    ref, rules = F.Reference(con), R.load_rules(con)
    b = joblib.load(s.artifacts_dir / "bundle.joblib")
    booster = xgb.Booster()
    booster.load_model(str(s.artifacts_dir / "xgb_model.json"))
    ring = b["ring_doctors"]

    def score(frame):
        X = F.build_features(frame, ref, extended=True, ring_doctors=ring)
        raw = booster.predict(xgb.DMatrix(X, feature_names=list(X.columns)))
        pct = ml_percentile(b["calibrator"].predict(raw), b["ml_reference_sorted"])
        return X, pct, R.rule_score(F.rule_inputs(frame, ref), rules).to_numpy()

    h = F.history_frame(con, extended=True)
    tr = (h.event_date < SPLIT_DATE).to_numpy()
    Xv, pv, rv = score(h[~tr])
    yv = h.label.to_numpy(bool)[~tr]
    live = F.live_frame(con, "silver")
    Xl, pl, rl = score(live)
    yl = E.holdout_labels(con).reindex(live.claim_id).to_numpy(bool)
    Xt = F.build_features(h[tr], ref, extended=True, ring_doctors=ring)
    yt = h.label.to_numpy(bool)[tr]

    out: dict = {}
    print(
        f"validation: {len(yv):,} claims, {yv.sum()} frauds | holdout: {len(yl):,} claims, {yl.sum()} frauds\n"
    )

    print("1) tied scores (percentile scale)")
    rng = np.random.default_rng(seed)
    for nm, sc, y in (("validation", pv, yv), ("holdout", pl, yl)):
        rnd = np.mean([AP(y, sc + rng.uniform(-1e-9, 1e-9, len(sc))) for _ in range(100)])
        print(
            f"   {nm}: {len(np.unique(sc)):,} distinct scores for {len(sc):,} claims; AP {AP(y, sc):.3f} as computed, {rnd:.3f} with ties broken at random"
        )
        out[f"{nm}_ap_tied"], out[f"{nm}_ap_random_ties"] = float(AP(y, sc)), float(rnd)

    print("\n2) precision in the top k, ML only (w=1.0) vs 90% ML + 10% rules (w=0.9)")
    ks = (5, 10, 20, 50, 100, 200)
    print("   k            " + "".join(f"{k:>7d}" for k in ks))
    for nm, sc, rr, y in (("validation", pv, rv, yv), ("holdout", pl, rl, yl)):
        for w in (1.0, 0.9):
            o = np.argsort(-hybrid_score(sc, rr, w), kind="stable")
            print(f"   {nm[:4]} w={w}   " + "".join(f"{y[o[:k]].mean():7.2f}" for k in ks))

    print("\n3) PR-AUC with and without the duplicate-flagged claims (duplicate_within_14d = 1)")
    for nm, X, sc, rr, y in (("validation", Xv, pv, rv, yv), ("holdout", Xl, pl, rl, yl)):
        keep = X.duplicate_within_14d.to_numpy() == 0
        a = {w: AP(y, hybrid_score(sc, rr, w)) for w in (1.0, 0.9)}
        c = {w: AP(y[keep], hybrid_score(sc[keep], rr[keep], w)) for w in (1.0, 0.9)}
        print(
            f"   {nm}: all {len(y):,} claims  w=1.0 {a[1.0]:.3f}  w=0.9 {a[0.9]:.3f} | without the {int((~keep).sum())} flagged  w=1.0 {c[1.0]:.3f}  w=0.9 {c[0.9]:.3f}"
        )
        out[nm] = {"all": a, "without_duplicates": c, "n_duplicates": int((~keep).sum())}

    print("\n4) bootstrap (claims resampled) 95% interval of AP(w=1.0) - AP(w=0.9)")
    for nm, sc, rr, y in (("validation", pv, rv, yv), ("holdout", pl, rl, yl)):
        d = []
        for _ in range(boots):
            i = rng.integers(0, len(y), len(y))
            d.append(AP(y[i], sc[i]) - AP(y[i], hybrid_score(sc[i], rr[i], 0.9)))
        lo, hi = np.percentile(d, [2.5, 97.5])
        print(
            f"   {nm}: [{lo:+.3f}, {hi:+.3f}]  share of resamples where 1.0 is better: {np.mean(np.array(d) > 0):.0%}"
        )
        out[f"{nm}_diff_ci"] = [float(lo), float(hi)]

    print("\n5) fraud rate among flagged claims, by period")
    print(
        f"   {'feature':22s}{'period':11s}{'flagged':>9s}{'% of claims':>13s}{'fraud rate':>12s}{'% of frauds':>13s}"
    )
    for f in ("duplicate_within_14d", "is_ring_doctor"):
        for nm, X, y in (("train", Xt, yt), ("validation", Xv, yv), ("holdout", Xl, yl)):
            m = X[f].to_numpy() == 1
            print(
                f"   {f:22s}{nm:11s}{m.sum():9d}{m.mean():13.2%}{y[m].mean():12.1%}{y[m].sum() / y.sum():13.1%}"
            )
    return out


if __name__ == "__main__":
    main()
