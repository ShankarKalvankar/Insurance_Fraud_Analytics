"""Phase 2 API tests. Builds a throwaway DuckDB + SQLite in a temp dir (VAR_DIR), so the real var/ is untouched."""

import shutil
import statistics
import time
from itertools import pairwise

import duckdb
import pytest
from fastapi.testclient import TestClient

from app import db as dbmod
from app.config import get_settings
from app.services import docs_service as ds

pytestmark = pytest.mark.skipif(
    not (get_settings().artifacts_dir / "bundle.joblib").exists(), reason="run train_models.py first"
)


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    var = tmp_path_factory.mktemp("var")
    mp = pytest.MonkeyPatch()
    mp.setenv("VAR_DIR", str(var))
    mp.setenv("ANALYST_USERNAME", "tester")
    mp.setenv("ANALYST_PASSWORD", "pw-test")
    mp.setenv("JWT_SECRET", "secret-test-secret-test-secret-test-32b")
    get_settings.cache_clear()
    dbmod._engine.cache_clear()
    from ingest import ingest
    from score_all import score_all

    ingest(verbose=False)
    score_all(verbose=False)
    from app.main import create_app

    with TestClient(create_app()) as c:
        r = c.post("/api/auth/login", json={"username": "tester", "password": "pw-test"})
        c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        yield c
    mp.undo()
    get_settings.cache_clear()
    dbmod._engine.cache_clear()


def expected_counts():
    """High/Medium counts computed straight from the stored scores (independent of the API's query-time banding)."""
    import json as _json

    thr = _json.loads((get_settings().artifacts_dir / "metrics.json").read_text())["thresholds"]
    con = duckdb.connect(str(get_settings().duckdb_path), read_only=True)
    try:
        q = "select count(*) from scores.claim_scores where origin='silver' and hybrid_score "
        high = con.execute(q + ">= ?", [thr["hybrid"]]).fetchone()[0]
        med = con.execute(q + ">= ? and hybrid_score < ?", [thr["medium_hybrid"], thr["hybrid"]]).fetchone()[
            0
        ]
    finally:
        con.close()
    return high, med


def test_health_open_and_auth_required():
    from app.main import create_app

    with TestClient(create_app()) as anon:
        assert anon.get("/api/health").json()["status"] == "ok"
        assert anon.get("/api/claims").status_code == 401
        assert anon.get("/api/overview").status_code == 401
        assert anon.get("/api/claims", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_login_wrong_password(client):
    assert client.post("/api/auth/login", json={"username": "tester", "password": "nope"}).status_code == 401
    assert client.get("/api/me").json() == {"username": "tester"}


def test_claims_pagination(client):
    p1 = client.get("/api/claims", params={"page": 1, "page_size": 25}).json()
    p2 = client.get("/api/claims", params={"page": 2, "page_size": 25}).json()
    assert p1["total"] == 11547 and p1["pages"] == 462 and len(p1["items"]) == 25
    assert not ({i["claim_id"] for i in p1["items"]} & {i["claim_id"] for i in p2["items"]})
    last = client.get("/api/claims", params={"page": 462, "page_size": 25}).json()
    assert len(last["items"]) == 11547 - 461 * 25


def test_claims_sorting(client):
    a = [
        i["claim_amount"]
        for i in client.get(
            "/api/claims", params={"sort": "claim_amount", "order": "desc", "page_size": 50}
        ).json()["items"]
    ]
    assert a == sorted(a, reverse=True)
    h = [
        i["hybrid_score"]
        for i in client.get(
            "/api/claims", params={"sort": "hybrid_score", "order": "asc", "page_size": 50}
        ).json()["items"]
    ]
    assert h == sorted(h)
    assert client.get("/api/claims", params={"sort": "drop table"}).status_code == 422


def test_claims_filters(client):
    assert client.get("/api/claims", params={"lob": "Motor"}).json()["total"] == 1500
    assert client.get("/api/claims", params={"lob": "Fire,Motor"}).json()["total"] == 2200
    high = client.get("/api/claims", params={"risk_band": "High", "page_size": 200}).json()
    assert high["total"] == expected_counts()[0] and all(
        i["risk_band"] == "High" and i["lob"] == "Health" for i in high["items"]
    )
    h5 = client.get("/api/claims", params={"hospital_id": "H05", "status": "Settled"}).json()
    assert h5["total"] > 0 and all(
        i["hospital_id"] == "H05" and i["claim_status"] == "Settled" for i in h5["items"]
    )
    d = client.get(
        "/api/claims", params={"date_from": "2026-01-01", "date_to": "2026-01-31", "page_size": 200}
    ).json()
    assert d["total"] > 0 and all("2026-01-01" <= i["submission_date"] <= "2026-01-31" for i in d["items"])
    assert client.get("/api/claims", params={"q": "DEMO-CLM-000001"}).json()["total"] == 1
    assert (
        client.get("/api/claims", params={"q": "demo-hs-004410"}).json()["total"] >= 1
    )  # policy search, case-insensitive
    assert client.get("/api/claims", params={"q": "Meera Joshi"}).json()["total"] >= 1  # claimant search
    assert client.get("/api/claims", params={"has_alert": True}).json()["total"] > 0
    assert client.get("/api/claims", params={"page_size": 500}).status_code == 422


def test_claim_detail_health(client):
    d = client.get("/api/claims/DEMO-CLM-000001").json()
    assert (
        d["claim"]["claim_id"] == "DEMO-CLM-000001"
        and d["policy"]["policy_number"] == d["claim"]["policy_number"]
    )
    assert d["customer"] and d["hospital"] and len(d["rule_factors"]) == 5 and len(d["shap_reasons"]) == 5
    assert d["scores"]["risk_band"] in ("Low", "Medium", "High") and 0 <= d["scores"]["ml_prob"] <= 1
    assert (
        d["severity"]["severity_estimate"] > 0
        and d["cohort"]["cohort_size"] > 0
        and d["is_live_arrival"] is False
    )
    assert sum(f["points"] for f in d["rule_factors"]) == d["scores"]["rule_score"]


def test_claim_detail_motor_has_no_scores_and_unknown_is_404(client):
    motor = client.get("/api/claims", params={"lob": "Motor", "page_size": 1}).json()["items"][0]["claim_id"]
    d = client.get(f"/api/claims/{motor}").json()
    assert d["scores"] is None and d["rule_factors"] == []
    assert client.get("/api/claims/NOPE").status_code == 404


def test_example_live_claim(client):
    d = client.get("/api/claims/DEMO-CLM-011549").json()
    assert (
        d["is_live_arrival"] and d["claim"]["claim_amount"] == 850200.0 and d["claim"]["hospital_id"] == "H05"
    )
    assert d["scores"]["rule_score"] == 60 and d["scores"]["risk_band"] == "High"
    assert {f["factor"]: f["points"] for f in d["rule_factors"]}["AMOUNT_VS_NORM"] == 35
    assert any("watchlist" in r["text"] for r in d["shap_reasons"])
    docs = client.get("/api/claims/DEMO-CLM-011549/documents").json()
    bill = [m for m in docs["mismatches"] if m["field_name"] == "bill_total"]
    assert (
        len(docs["documents"]) == 3
        and bill
        and bill[0]["severity"] == "high"
        and bill[0]["value"] == "571500"
    )
    assert client.get("/api/claims/DEMO-CLM-011549/events").json()[0]["status"] == "Submitted"


def test_events_sorted(client):
    ev = client.get("/api/claims/DEMO-CLM-000001/events").json()
    assert ev[0]["status"] == "Submitted" and [e["event_ts"] for e in ev] == sorted(e["event_ts"] for e in ev)
    assert client.get("/api/claims/NOPE/events").status_code == 404


def test_documents_and_file_serving(client):
    cid = "DEMO-CLM-000037"
    docs = client.get(f"/api/claims/{cid}/documents").json()
    assert docs["summary"]["documents"] == 3 and all(d["file_exists"] for d in docs["documents"])
    r = client.get(docs["documents"][0]["url"])
    assert r.status_code == 200 and len(r.content) > 1000 and "cache-control" in r.headers
    assert client.get("/api/documents/DOC-DOES-NOT-EXIST/file").status_code == 404
    assert client.get("/api/documents/..%2F..%2Fetc%2Fpasswd/file").status_code == 404


def test_compare_logic_uncertain_is_never_mismatch():
    claim = {
        "claim_amount": 100000.0,
        "tpa_claimant_name": "Asha Rao",
        "admission_date": "2026-01-02",
        "procedure_code": "P1",
    }
    assert ds.compare("bill_total", "60000", 0.9, claim)["status"] == "mismatch"
    assert ds.compare("bill_total", "60000", 0.5, claim)["status"] == "uncertain"
    assert ds.compare("bill_total", "100500", 0.9, claim)["status"] == "match"  # within 1%
    assert ds.compare("patient_name", " asha RAO ", 0.9, claim)["status"] == "match"
    assert ds.compare("patient_name", "Someone Else", 0.9, claim)["status"] == "mismatch"
    assert ds.compare("admission_date", "2026-01-03", 0.9, claim)["status"] == "mismatch"
    assert ds.compare("unknown_field", "x", 0.9, claim)["status"] == "n/a"


def test_file_path_traversal_is_blocked(client, tmp_path):
    copy = tmp_path / "copy.duckdb"
    shutil.copy(get_settings().duckdb_path, copy)
    con = duckdb.connect(str(copy))
    con.execute(
        "update silver.claim_documents set file_path = '../csv/silver/claims.csv' where document_id = 'DOC-000037-01'"
    )
    assert ds.resolve_file(con, "DOC-000037-01") is None  # inside Data/ but outside demo_docs
    con.execute(
        "update silver.claim_documents set file_path = '../../../../etc/passwd' where document_id = 'DOC-000037-01'"
    )
    assert ds.resolve_file(con, "DOC-000037-01") is None
    assert ds.resolve_file(con, "DOC-000037-02") is not None
    con.close()


def test_overview(client):
    o = client.get("/api/overview").json()
    k = o["kpis"]
    assert k["total_claims"] == 11547 and k["health_claims"] == 9347 and k["flagged"] == expected_counts()[0]
    assert abs(k["fraud_review_rate"] - expected_counts()[0] / 9347) < 1e-9 and k["open_alerts"] == 84
    assert (
        o["by_hospital"][0]["hospital_id"] == "H05"
        and len(o["by_procedure"]) == 8
        and len(o["monthly"]) >= 12
    )
    assert sum(m["claims"] for m in o["monthly"]) == 11547


def test_model_endpoints(client):
    m = client.get("/api/model/metrics").json()
    assert "pr_curve" not in m["validation_time_split"]["xgboost"]
    assert (
        "pr_curve"
        in client.get("/api/model/metrics", params={"curves": True}).json()["validation_time_split"][
            "xgboost"
        ]
    )
    lo = client.get("/api/model/threshold", params={"value": 60, "score": "hybrid"}).json()
    hi = client.get("/api/model/threshold", params={"value": 90, "score": "hybrid"}).json()
    assert (
        lo["flagged"] > hi["flagged"] > 0
        and lo["recall"] >= hi["recall"]
        and lo["n"] == 9347
        and lo["n_fraud"] == 192
    )
    assert client.get("/api/model/threshold", params={"value": 0.1, "score": "bogus"}).status_code == 422


def test_alert_ack_flow_and_audit(client):
    open_before = client.get("/api/alerts", params={"status": "open"}).json()
    aid = open_before["items"][0]["alert_id"]
    r = client.post(f"/api/alerts/{aid}/ack", json={"comment": "checked"})
    assert r.status_code == 200 and r.json()["acknowledged_by"] == "tester"
    assert client.post(f"/api/alerts/{aid}/ack").status_code == 409
    assert client.post("/api/alerts/NOPE/ack").status_code == 404
    assert client.get("/api/alerts", params={"status": "open"}).json()["total"] == open_before["total"] - 1
    assert client.get("/api/overview").json()["kpis"]["open_alerts"] == 83
    a = client.get("/api/audit", params={"type": "alert"}).json()["items"][0]
    assert (
        a["action"] == "alert.ack"
        and a["user"] == "tester"
        and a["entity_id"] == aid
        and a["before"] == {"acknowledged": False}
        and a["after"] == {"acknowledged": True}
    )


def test_settings_change_is_audited_and_validated(client):
    before = client.get("/api/settings").json()["current"]
    assert client.put("/api/settings", json={}).status_code == 422
    assert (
        client.put("/api/settings", json={"risk_medium_hybrid": 99, "risk_high_hybrid": 50}).status_code
        == 422
    )
    assert client.put("/api/settings", json={"hybrid_ml_weight": 2}).status_code == 422
    r = client.put("/api/settings", json={"risk_high_hybrid": 99})
    assert r.status_code == 200
    assert (
        client.get("/api/claims", params={"risk_band": "High"}).json()["total"] < expected_counts()[0]
    )  # stricter cut-off, fewer High
    log = client.get("/api/audit", params={"type": "setting"}).json()["items"][0]
    assert log["before"] == {"risk_high_hybrid": before["risk_high_hybrid"]} and log["after"] == {
        "risk_high_hybrid": 99.0
    }
    client.put("/api/settings", json={"risk_high_hybrid": before["risk_high_hybrid"]})
    assert client.get("/api/claims", params={"risk_band": "High"}).json()["total"] == expected_counts()[0]
    assert client.get("/api/claims", params={"risk_band": "Medium"}).json()["total"] == expected_counts()[1]


def test_audit_filters(client):
    assert client.get("/api/audit", params={"user": "tester"}).json()["total"] >= 1
    assert client.get("/api/audit", params={"user": "nobody"}).json()["total"] == 0
    assert client.get("/api/audit", params={"type": "auth"}).json()["total"] >= 1


def test_claims_list_latency_p95_under_200ms(client):
    calls = [
        {"page_size": 50},
        {"sort": "hybrid_score", "order": "desc", "page_size": 50},
        {"risk_band": "High,Medium", "page_size": 50},
        {"q": "DEMO-CLM-0042", "page_size": 50},
        {"hospital_id": "H05", "sort": "claim_amount", "page": 3},
        {"lob": "Health", "status": "Settled", "page": 40},
        {"date_from": "2026-03-01", "date_to": "2026-06-30", "sort": "rule_score", "order": "desc"},
        {"has_alert": True, "page_size": 100},
    ]
    client.get("/api/claims")  # warm up
    times = []
    for i in range(120):
        t = time.perf_counter()
        assert client.get("/api/claims", params=calls[i % len(calls)]).status_code == 200
        times.append((time.perf_counter() - t) * 1000)
    p95 = sorted(times)[int(0.95 * len(times)) - 1]
    print(
        f"\n/api/claims over {len(times)} calls: median {statistics.median(times):.1f} ms, p95 {p95:.1f} ms, max {max(times):.1f} ms"
    )
    assert p95 < 200


def test_refuses_default_credentials_without_dev_mode(monkeypatch):
    from app.config import Settings
    from app.main import create_app

    monkeypatch.setattr(
        "app.main.get_settings", lambda: Settings(analyst_password="change-me", dev_mode=False)
    )
    with pytest.raises(RuntimeError, match="Refusing to start"), TestClient(create_app()):
        pass
    monkeypatch.setattr(
        "app.main.get_settings", lambda: Settings(analyst_password="change-me", dev_mode=True)
    )
    with TestClient(create_app()) as c:
        assert c.get("/api/health").status_code == 200


def test_threshold_sweep_matches_single_threshold_endpoint(client):
    sw = client.get("/api/model/threshold-sweep").json()
    pts = sw["points"]
    assert sw["n"] == 9347 and pts[0]["t"] == 0 and pts[-1]["t"] == 100
    assert all(a["flagged"] >= b["flagged"] for a, b in pairwise(pts))  # stricter cut-off never flags more
    assert pts[0]["flagged"] == sw["n"] and pts[0]["recall"] == 1.0
    t = 93.5
    one = client.get("/api/model/threshold", params={"value": t, "score": "hybrid"}).json()
    at = next(p for p in pts if p["t"] == t)
    assert at["flagged"] == one["flagged"] and abs(at["recall"] - one["recall"]) < 1e-9
    assert sw["high"] > sw["medium"] and sw["ml_weight"] == 1.0


def test_threshold_sweep_needs_login(client):
    from fastapi.testclient import TestClient

    from app.main import app

    assert TestClient(app).get("/api/model/threshold-sweep").status_code == 401


def test_sign_in_cookie_keeps_you_signed_in_without_the_bearer_token(client):
    saved = client.headers.pop("Authorization")
    try:
        r = client.post("/api/auth/login", json={"username": "tester", "password": "pw-test"})
        cookie = r.headers["set-cookie"]
        assert "fraud_session" in cookie and "HttpOnly" in cookie
        assert client.get("/api/me").json() == {"username": "tester"}  # cookie only, no Bearer header
        client.post("/api/auth/logout")
        assert client.get("/api/me").status_code == 401
    finally:
        client.headers["Authorization"] = saved
        client.cookies.clear()
