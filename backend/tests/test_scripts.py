"""The check scripts must fail cleanly (not crash, not call out) when a provider is not usable, and the diff helper must see changes."""

from check_reproducibility import diff
from real_llm_check import usable

from app.config import Settings


def test_provider_without_key_is_reported_not_called():
    assert usable("mock", Settings()) is None
    assert "ANTHROPIC_API_KEY" in usable("anthropic", Settings(anthropic_api_key=""))
    assert "OPENAI_API_KEY" in usable("openai", Settings(openai_api_key=""))
    assert "not reachable" in usable("ollama", Settings(ollama_base_url="http://127.0.0.1:9"))
    assert "unknown" in usable("nope", Settings())


def test_reproducibility_diff_ignores_timestamps_but_sees_number_changes():
    a = {"trained_at": "x", "m": {"auc": 0.8, "curve": [[0, 1], [1, 0]]}}
    assert diff(a, {"trained_at": "y", "m": {"auc": 0.8, "curve": [[0, 1], [1, 0]]}})[1] == []
    assert diff(a, {"m": {"auc": 0.8000001, "curve": [[0, 1], [1, 0]]}})[1] == ["/m/auc"]
    assert diff(a, {"m": {"auc": 0.8}})[1] != []  # a missing curve is a difference
