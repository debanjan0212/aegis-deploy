"""A stand-in for a model, so the install can be tried, and tested in CI, with no model at all.

It does not think. It follows three fixed rules, which is enough to show a question travelling through the
router, the guard, the tools and the record:
  - a question with the word "restart" in it: ask for the deployment `hello` in `demo` to be restarted,
  - any other question: ask for the pods in `demo`,
  - once a tool has answered: say what it returned.
Replace it with a real model by pointing IRIS_LOCAL_URL at one (see the README).
"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def wants(tool: str, **arguments: str) -> dict:
    function = {"name": tool, "arguments": json.dumps(arguments)}
    return {"role": "assistant", "content": None, "tool_calls": [{"id": "call-1", "type": "function", "function": function}]}


def next_message(messages: list[dict]) -> dict:
    last = messages[-1]
    if last.get("role") == "tool":
        return {"role": "assistant", "content": "This is the stand-in model. The tool returned:\n" + str(last.get("content", ""))[:800]}
    if "restart" in str(last.get("content", "")).lower():
        return wants("kubernetes__restart_deployment", namespace="demo", name="hello")
    return wants("kubernetes__list_pods", namespace="demo")


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 - the name http.server looks for
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        answer = {"object": "chat.completion", "model": "stand-in", "choices": [{"index": 0, "message": next_message(body["messages"])}]}
        self.reply(answer | {"usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}})

    def do_GET(self) -> None:  # noqa: N802
        self.reply({"status": "ok"})

    def reply(self, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_: object) -> None:
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9000), Handler).serve_forever()  # noqa: S104  # nosec B104 - a pod, reached only by iris
