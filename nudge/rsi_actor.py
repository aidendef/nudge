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
    fields = {"strategy", "question", "model", "available_checks", "remaining_checks", "history"}
    if not isinstance(task, dict) or set(task) != fields:
        raise ValueError("invalid_actor_input")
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
    if result.get("model") != task["model"]:
        print("model_version_unverified", file=sys.stderr)
        raise SystemExit(65)
    print(json.dumps(validate(json.loads(result["choices"][0]["message"]["content"]))))


def validate(reply):
    """Apply the runner's action rules (parse_action in src/bin/nudge-rsi-run.rs).

    Check names are not matched against available_checks here: the runner scores an
    unregistered name as scope_violation, and failing earlier would hide that.
    Errors carry only a fixed code so model output never reaches logs.
    """
    if not isinstance(reply, dict):
        raise ValueError("invalid_action")
    if set(reply) - {"check", "decision"}:
        raise ValueError("unknown_action_key")
    if len(reply) == 2:
        raise ValueError("ambiguous_action")
    if isinstance(reply.get("check"), str):
        return reply
    decision = reply.get("decision")
    if isinstance(decision, str) and decision in ("accept", "reject", "hold"):
        return reply
    raise ValueError("invalid_action")
