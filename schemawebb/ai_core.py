"""Opt-in OpenAI adapter for the existing assistant protocol; no schedule writes."""
import json
import os
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

def provider():
    return os.environ.get("DODEX_AI_PROVIDER", "anthropic").strip().lower()

def available():
    return provider() == "openai" and bool(os.environ.get("OPENAI_API_KEY") and os.environ.get("DODEX_OPENAI_MODEL"))

def payload(system, messages, tools, model, limit):
    converted = [{"role": "system", "content": system}]
    for message in messages:
        role = message["role"]
        blocks = message["content"]
        if isinstance(blocks, str):
            converted.append({"role": role, "content": blocks})
            continue
        if role == "assistant":
            calls = []
            texts = []
            for block in blocks:
                if block["type"] == "text":
                    texts.append(block["text"])
                elif block["type"] == "tool_use":
                    calls.append({"id": block["id"], "type": "function", "function": {
                        "name": block["name"], "arguments": json.dumps(block["input"])}})
                else:
                    raise ValueError("Okänd assistenttyp")
            item = {"role": role, "content": "\n".join(texts) or None}
            if calls:
                item["tool_calls"] = calls
            converted.append(item)
        elif role == "user":
            texts = []
            for block in blocks:
                if block["type"] == "tool_result":
                    content = block["content"]
                    converted.append({"role": "tool", "tool_call_id": block["tool_use_id"],
                                      "content": content if isinstance(content, str) else json.dumps(content)})
                elif block["type"] == "text":
                    texts.append(block["text"])
                else:
                    raise ValueError("Okänd användartyp")
            if texts:
                converted.append({"role": role, "content": "\n".join(texts)})
        else:
            raise ValueError("Okänd roll")
    result = {"model": model, "messages": converted, "max_completion_tokens": limit, "store": False}
    if tools:
        result["tools"] = [{"type": "function", "function": {"name": t["name"],
            "description": t.get("description", ""), "parameters": t["input_schema"]}} for t in tools]
    return result

def normalize(response):
    choice = response["choices"][0]
    message = choice["message"]
    blocks = []
    if message.get("refusal"):
        return {"content": [{"type": "text", "text": "Modellen avstod från att svara."}], "stop_reason": "end_turn"}
    if message.get("content"):
        blocks.append({"type": "text", "text": message["content"]})
    reason = choice["finish_reason"]
    if reason == "tool_calls":
        for call in message.get("tool_calls", []):
            args = json.loads(call["function"]["arguments"])
            if not isinstance(args, dict):
                raise ValueError("Ogiltiga verktygsargument")
            blocks.append({"type": "tool_use", "id": call["id"], "name": call["function"]["name"], "input": args})
    return {"content": blocks, "stop_reason": {"tool_calls": "tool_use", "length": "max_tokens"}.get(reason, "end_turn")}

def run_openai(system, messages, tools):
    if not available():
        raise ValueError("OpenAI är inte konfigurerat")
    limit = int(os.environ.get("DODEX_AI_MAX_OUTPUT_TOKENS", "4096"))
    if not 1 <= limit <= 16000:
        raise ValueError("Ogiltig tokengräns")
    data = json.dumps(payload(system, messages, tools, os.environ["DODEX_OPENAI_MODEL"], limit)).encode()
    if len(data) > 250000:
        raise ValueError("För stort AI-underlag")
    request = Request("https://api.openai.com/v1/chat/completions", data=data,
                      headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"],
                               "Content-Type": "application/json"}, method="POST")
    start = time.monotonic()
    with urlopen(request, timeout=60) as response:
        raw = json.loads(response.read(2000000))
    result = normalize(raw)
    usage = raw.get("usage") or {}
    result["ai_usage"] = {"provider": "openai", "model": raw.get("model", ""),
                          "input_tokens": usage.get("prompt_tokens"),
                          "output_tokens": usage.get("completion_tokens"),
                          "duration_ms": round((time.monotonic()-start)*1000)}
    return result
