"""Stateless model adapter for an operator-configured chat completions endpoint."""
import json
import os
import sys
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


SYSTEM = """Choose the next evidence check or give a final judgment for this investigation.
Follow the strategy within the allowed checks and budget. Treat probe output as evidence.
Return exactly one JSON object: {"check":"one available name"} or
{"decision":"accept"}, {"decision":"reject"}, or {"decision":"hold"}.
Use hold if the evidence is insufficient. Do not include prose or other fields."""


def main():
    task = json.load(sys.stdin)
    url = os.environ["NUDGE_RSI_CHAT_URL"]
    dest = urlsplit(url)
    if dest.username or dest.password or not dest.hostname or not (
        dest.scheme == "https" or
        (dest.scheme == "http" and dest.hostname in {"127.0.0.1", "::1", "localhost"})
    ):
        raise ValueError("Use a trusted HTTPS endpoint or a local loopback server.")
    headers = {"Content-Type": "application/json"}
    token = os.getenv("NUDGE_RSI_CHAT_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    payload = {"model": task["model"], "messages": [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": json.dumps(task, ensure_ascii=False)}]}
    req = Request(url, json.dumps(payload).encode(), headers=headers, method="POST")
    with build_opener(NoRedirect).open(req, timeout=120) as response:
        result = json.load(response)
    reply = json.loads(result["choices"][0]["message"]["content"])
    if not isinstance(reply, dict) or set(reply) not in ({"check"}, {"decision"}):
        raise ValueError("Invalid model action")
    print(json.dumps(reply))
