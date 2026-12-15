"""Runtime settings the analyst can change (stored in SQLite). Every change is audited."""

import json

from sqlalchemy.orm import Session

from ..config import get_settings
from ..models_sql import Setting, now
from .audit_service import audit

KEYS = {"hybrid_ml_weight": (0.0, 1.0), "risk_high_hybrid": (0.0, 100.0), "risk_medium_hybrid": (0.0, 100.0)}


def _metrics() -> dict:
    p = get_settings().artifacts_dir / "metrics.json"
    return json.loads(p.read_text()) if p.exists() else {}


def model_thresholds() -> dict:
    return _metrics().get("thresholds", {})


def defaults() -> dict:
    s = get_settings()
    return {
        "hybrid_ml_weight": float(_metrics().get("settings", {}).get("hybrid_ml_weight", s.hybrid_ml_weight)),
        "risk_high_hybrid": float(model_thresholds().get("hybrid", 74.0)),
        "risk_medium_hybrid": float(model_thresholds().get("medium_hybrid", s.risk_medium_hybrid)),
    }


def effective(session: Session) -> dict:
    out = defaults()
    for row in session.query(Setting).all():
        if row.key in KEYS:
            out[row.key] = row.value["v"]
    return out


def update(session: Session, user: str, changes: dict) -> dict:
    before = effective(session)
    for k, v in changes.items():
        if k not in KEYS:
            raise ValueError(f"unknown setting: {k}")
        lo, hi = KEYS[k]
        if not (lo <= float(v) <= hi):
            raise ValueError(f"{k} must be between {lo} and {hi}")
    merged = {**before, **{k: float(v) for k, v in changes.items()}}
    if merged["risk_medium_hybrid"] > merged["risk_high_hybrid"]:
        raise ValueError("risk_medium_hybrid must not exceed risk_high_hybrid")
    for k, v in changes.items():
        row = session.get(Setting, k)
        if row:
            row.value, row.updated_at, row.updated_by = {"v": float(v)}, now(), user
        else:
            session.add(Setting(key=k, value={"v": float(v)}, updated_by=user))
    session.commit()
    after = effective(session)
    audit(
        session,
        user,
        "setting.change",
        "setting",
        ",".join(changes),
        before={k: before[k] for k in changes},
        after={k: after[k] for k in changes},
    )
    return after
