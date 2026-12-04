from schemawebb import ai_core

def test_opt_in(monkeypatch):
    monkeypatch.delenv("DODEX_AI_PROVIDER", raising=False)
    assert ai_core.provider() == "anthropic"
    assert not ai_core.available()

def test_tool_roundtrip():
    messages = [{"role":"assistant","content":[{"type":"tool_use","id":"a","name":"las_schema","input":{}}]},
                {"role":"user","content":[{"type":"tool_result","tool_use_id":"a","content":"{}"}]}]
    p = ai_core.payload("test", messages, [], "test-model", 100)
    assert p["messages"][1]["tool_calls"][0]["id"] == "a"
    assert p["messages"][2]["tool_call_id"] == "a"
    assert p["store"] is False
    r = ai_core.normalize({"choices":[{"finish_reason":"tool_calls","message":{"tool_calls":[
        {"id":"a","function":{"name":"las_schema","arguments":"{}"}}]}}]})
    assert r["stop_reason"] == "tool_use"
    assert r["content"][0]["input"] == {}

def test_truncated_tool_not_executed():
    r = ai_core.normalize({"choices":[{"finish_reason":"length","message":{"tool_calls":[
        {"id":"a","function":{"name":"x","arguments":"{"}}]}}]})
    assert r == {"content": [], "stop_reason": "max_tokens"}
