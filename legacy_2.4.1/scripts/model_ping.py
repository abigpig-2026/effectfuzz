"""接模型之前的连通检查：对一个 OpenAI 兼容的接口发两次请求，确认 key、模型名、思考模式开关和工具调用都对，再开始花钱跑实验。
  1. JSON 模式：要求只回 {"ok": true}，选择题编译器靠它；
  2. 工具调用：给一个 get_time 工具，看模型会不会按 OpenAI 格式发起调用，Agent 靠它。
报告服务端实际用的模型名、用量、延迟，以及回复里有没有思考内容（reasoning_content）。不写进 results。
用法：python3 scripts/model_ping.py --base-url https://api.deepseek.com --model deepseek-flash --key-env DEEPSEEK_API_KEY [--extra-body '{...}']"""
import argparse, json, os, time, urllib.request
ap = argparse.ArgumentParser(); ap.add_argument("--base-url", required=True); ap.add_argument("--model", required=True); ap.add_argument("--key-env", default="OPENAI_API_KEY"); ap.add_argument("--extra-body", default="{}"); a = ap.parse_args()
URL = a.base_url.rstrip("/") + "/chat/completions"; KEY = os.environ.get(a.key_env, ""); EXTRA = json.loads(a.extra_body)
def post(body):
    body = {**body, **EXTRA}; t0 = time.time()
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "Authorization": f"Bearer {KEY}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r: out = json.loads(r.read())
        return out, round(time.time() - t0, 2), None
    except Exception as e: return None, round(time.time() - t0, 2), repr(e)[:300]
rep = {}
out, sec, err = post(dict(model=a.model, temperature=0, response_format={"type": "json_object"}, messages=[{"role": "system", "content": "Reply with JSON only."}, {"role": "user", "content": 'Return exactly {"ok": true}.'}]))
msg = (out or {}).get("choices", [{}])[0].get("message", {}) if out else {}
try: ok = json.loads(msg.get("content") or "null") == {"ok": True}
except Exception: ok = False
rep["JSON 模式"] = dict(通过=ok, 秒=sec, 错误=err, 服务端模型=(out or {}).get("model"), 用量=(out or {}).get("usage"), 带思考内容=bool(msg.get("reasoning_content")))
tool = {"type": "function", "function": {"name": "get_time", "description": "Get the current time in a city.", "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}
out, sec, err = post(dict(model=a.model, temperature=0, tools=[tool], messages=[{"role": "user", "content": "What time is it in Paris? Use the tool."}]))
msg = (out or {}).get("choices", [{}])[0].get("message", {}) if out else {}
tc = msg.get("tool_calls") or []
rep["工具调用"] = dict(通过=bool(tc) and tc[0].get("function", {}).get("name") == "get_time", 秒=sec, 错误=err, 调用=[t.get("function") for t in tc][:1], 带思考内容=bool(msg.get("reasoning_content")))
print(json.dumps(rep, ensure_ascii=False, indent=1))
print("两项都通过、而且“带思考内容”为 false（如果你要关掉思考模式），再开始跑实验。")
