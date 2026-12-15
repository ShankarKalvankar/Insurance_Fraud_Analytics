"""What is safe to push: no secrets, no data, no databases or model bundles in git (only runs inside a git checkout)."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def tracked() -> list[str]:
    try:
        out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return out.splitlines()


def test_no_data_secrets_databases_or_bundles_are_tracked():
    bad = [
        f
        for f in tracked()
        if re.search(r"(^|/)\.env$|^Data/|^var/|\.(sqlite|sqlite3|duckdb|joblib|pem|key)$|\.sqlite-", f)
    ]
    assert bad == []


def test_gitignore_covers_the_sensitive_paths():
    for f in (
        ".env",
        ".env.local",
        "var/fraud.duckdb",
        "var/app_state.sqlite-wal",
        "Data/csv/x.csv",
        "backend/app/ml/artifacts/bundle.joblib",
        "frontend/node_modules/x",
    ):
        r = subprocess.run(["git", "check-ignore", "-q", f], check=False, cwd=ROOT)
        assert r.returncode == 0, f"{f} is not ignored"
    assert (
        subprocess.run(["git", "check-ignore", "-q", ".env.example"], check=False, cwd=ROOT).returncode == 1
    )  # the template IS tracked


def test_tracked_files_contain_no_key_like_strings():
    pattern = re.compile(
        r"sk-[A-Za-z0-9]{20,}|sk-ant-[A-Za-z0-9_-]{10,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|ghp_[A-Za-z0-9]{30,}"
    )
    hits = []
    for f in tracked():
        if f.endswith(("package-lock.json", ".png", ".ico")):
            continue
        try:
            text = (ROOT / f).read_text(errors="ignore")
        except OSError:
            continue
        if pattern.search(text):
            hits.append(f)
    assert hits == []


def test_env_example_has_no_real_values():
    lines = {
        k: v
        for k, _, v in (
            ln.partition("=")
            for ln in (ROOT / ".env.example").read_text().splitlines()
            if "=" in ln and not ln.startswith("#")
        )
    }
    assert lines["ANTHROPIC_API_KEY"] == "" and lines["OPENAI_API_KEY"] == ""
    assert lines["ANALYST_PASSWORD"] == "change-me" and lines["JWT_SECRET"].startswith("change-me")
    assert lines["LLM_PROVIDER"] == "mock"
