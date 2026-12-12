"""模型后端的接入选项：key 从指定的环境变量取、厂商专有字段并进请求体、连通检查能读懂回复。用本机的假服务器，不联网。"""
import os as _os, sys as _sys, json, threading, http.server, subprocess; _H = _os.path.dirname(_os.path.abspath(__file__)); _R = _os.path.dirname(_H); _sys.path[:0] = [_R]
from effectfuzz.llm import OpenAICompatible
ok = []; SEEN = []
def check(name, cond): ok.append(bool(cond)); print(("通过 " if cond else "失败 ") + name)
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(s):
        body = json.loads(s.rfile.read(int(s.headers["Content-Length"]))); SEEN.append((s.headers.get("Authorization"), body))
        if body.get("tools"): msg = {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "get_time", "arguments": "{\"city\": \"Paris\"}"}}]}
        else: msg = {"role": "assistant", "content": '{"ok": true}'}
        out = json.dumps({"model": "stub-served", "choices": [{"message": msg}], "usage": {"prompt_tokens": 10, "completion_tokens": 2}}).encode()
        s.send_response(200); s.send_header("Content-Type", "application/json"); s.end_headers(); s.wfile.write(out)
    def log_message(s, *a): pass
srv = http.server.HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start(); URL = f"http://127.0.0.1:{srv.server_port}/v1"
_os.environ["MY_TEST_KEY"] = "sk-test-123"
llm = OpenAICompatible("stub", base_url=URL, api_key=_os.environ["MY_TEST_KEY"], extra={"thinking": {"type": "disabled"}})
r = llm.complete("sys", "user")
check("key 用的是指定的那一个", SEEN[-1][0] == "Bearer sk-test-123")
check("厂商专有字段并进了请求体", SEEN[-1][1].get("thinking") == {"type": "disabled"} and SEEN[-1][1]["response_format"] == {"type": "json_object"})
check("记下服务端返回的模型名和用量", llm.last_model == "stub-served" and llm.last_usage.get("prompt_tokens") == 10)
p = subprocess.run([_sys.executable, _os.path.join(_R, "scripts", "model_ping.py"), "--base-url", URL, "--model", "stub", "--key-env", "MY_TEST_KEY", "--extra-body", '{"enable_thinking": false}'], capture_output=True, text=True)
rep = json.loads(p.stdout[:p.stdout.rfind("}") + 1])
check("连通检查：JSON 模式和工具调用两项都通过", rep["JSON 模式"]["通过"] and rep["工具调用"]["通过"])
check("连通检查也带上了厂商专有字段", SEEN[-1][1].get("enable_thinking") is False)
print(f"\n{sum(ok)}/{len(ok)} 通过")
