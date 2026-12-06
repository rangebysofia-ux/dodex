from concurrent.futures import ThreadPoolExecutor
import pytest
from schemawebb import ai_control

def test_quota_and_metadata(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEMA_DATA", str(tmp_path))
    monkeypatch.setenv("DODEX_AI_DAILY_REQUESTS", "2")
    first = ai_control.reserve("openai", "test")
    ai_control.finish(first, True, 20, {"input_tokens": 10, "output_tokens": 5})
    second = ai_control.reserve("anthropic", "test")
    ai_control.finish(second, False, 30)
    with pytest.raises(ai_control.QuotaExceeded):
        ai_control.reserve("openai", "test")
    s = ai_control.summary()
    assert s["used"] == 2
    assert sum(g["errors"] for g in s["groups"]) == 1
    assert sum(g["measured"] for g in s["groups"]) == 1

def test_atomic_quota(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEMA_DATA", str(tmp_path))
    monkeypatch.setenv("DODEX_AI_DAILY_REQUESTS", "3")
    ai_control.summary()
    def attempt(_):
        try:
            ai_control.reserve("openai", "test")
            return 1
        except ai_control.QuotaExceeded:
            return 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(attempt, range(12))) == 3
