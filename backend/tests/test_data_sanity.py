"""Phase 0: ingest runs, and row counts match section 4 of the spec."""

from app.config import get_settings


def n(con, sql):
    return con.execute(sql).fetchone()[0]


def test_data_dir_layout():
    d = get_settings().data_dir
    assert d.name == "Data"
    assert (
        (d / "csv").is_dir()
        and (d / "demo_docs").is_dir()
        and (d / "stream" / "claim_events.jsonl").is_file()
    )


def test_table_counts_match_spec(con):
    assert n(con, "select count(*) from silver.customers") == 7743
    assert n(con, "select count(*) from silver.policies") == 8873
    assert n(con, "select count(*) from silver.claims") == 11547
    assert dict(con.execute("select lob, count(*) from silver.claims group by 1").fetchall()) == {
        "Health": 9347,
        "Motor": 1500,
        "Fire": 700,
    }
    assert n(con, "select count(*) from silver.claim_events") == 44288
    assert n(con, "select count(*) from silver.claim_documents") == 1014
    assert n(con, "select count(distinct claim_id) from silver.claim_documents") == 338
    assert n(con, "select count(*) from live.tpa_claims_raw") == 24
    assert n(con, "select count(*) from live.document_manifest_raw") == 72
    assert n(con, "select count(*) from silver.health_claims_history") == 33000
    assert n(con, "select count(*) from silver.health_claims_history_extended") == 30000
    assert n(con, "select count(*) from gold.model_scores_writeback") == 0


def test_stream_lines_equal_events():
    p = get_settings().data_dir / "stream" / "claim_events.jsonl"
    with open(p, encoding="utf8") as fh:
        assert sum(1 for _ in fh) == 44288


def test_types_and_flags(con):
    types = dict(con.execute("describe silver.health_claims_history").fetchall()[i][:2] for i in range(14))
    assert types["confirmed_fraud"] == "BOOLEAN" and types["claim_month"] == "DATE"
    assert n(con, "select count(*) from silver.health_claims_history where confirmed_fraud") == 811
    # phone numbers keep leading zeros
    assert n(con, "select count(*) from silver.claims where tpa_claimant_phone like '0%'") > 0


def test_referential_integrity(con):
    assert (
        n(
            con,
            "select count(*) from silver.claims c left join silver.policies p using(policy_number) where p.policy_number is null",
        )
        == 0
    )
    assert (
        n(
            con,
            "select count(*) from silver.policies p left join silver.customers c using(customer_id) where c.customer_id is null",
        )
        == 0
    )
    assert (
        n(
            con,
            "select count(*) from silver.claim_events e left join silver.claims c using(claim_id) where c.claim_id is null",
        )
        == 0
    )
    assert (
        n(
            con,
            "select count(*) from live.tpa_claims_raw l left join silver.policies p on p.policy_number = l.policy_ref where p.policy_number is null",
        )
        == 0
    )


def test_answer_key_is_isolated_in_eval_schema(con):
    schemas = {
        r[0]
        for r in con.execute(
            "select distinct table_schema from information_schema.tables where table_name like '%fraud_labels%'"
        ).fetchall()
    }
    assert schemas == {"eval"}


def test_ingest_is_idempotent(db_path):
    from ingest import ingest

    before = ingest(db_path=db_path.with_name("again.duckdb"), verbose=False)
    after = ingest(db_path=db_path.with_name("again.duckdb"), verbose=False)
    assert before == after
