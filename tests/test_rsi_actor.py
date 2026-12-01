"""Drive the installed nudge-rsi-actor process against a real loopback HTTP server."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import subprocess
import sys
import threading

import pytest

ACTOR = Path(sys.executable).parent / "nudge-rsi-actor"
TASK = {"strategy": "compare state before and after", "question": "is the change safe?",
        "model": "pinned-model-2026-01", "available_checks": ["probe-a", "probe-b"],
        "remaining_checks": 2, "history": []}


class Endpoint(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.seen.append((self.path, dict(self.headers), body))
        status, headers, payload = self.server.respond(self.path)
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = do_POST

    def log_message(self, *args):
        pass


@pytest.fixture
def endpoint():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
    server.seen = []
    server.respond = lambda path: (500, {}, b"")
    server.url = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join()


def completion(content):
    """A chat completion whose message content is the given text (or JSON-encoded value)."""
    text = content if isinstance(content, str) else json.dumps(content)
    return 200, {"Content-Type": "application/json"}, json.dumps(
        {"model": TASK["model"], "choices": [{"message": {"role": "assistant", "content": text}}]}).encode()


def run_actor(url, tmp_path, token=None, task=TASK, extra_env=None):
    assert ACTOR.exists(), "install the console script first: uv pip install --python .venv/bin/python -e '.[test]'"
    env = {"PATH": "/usr/bin:/bin", "NUDGE_RSI_CHAT_URL": url, "no_proxy": "127.0.0.1,localhost"}
    if token:
        env["NUDGE_RSI_CHAT_TOKEN"] = token
    env.update(extra_env or {})
    return subprocess.run([str(ACTOR)], input=json.dumps(task), capture_output=True, text=True,
                          env=env, cwd=tmp_path, timeout=30)


def failed_quietly(result, *secrets_):
    """Non-zero exit, nothing on stdout for the runner to parse, and no secret in either stream."""
    leaked = any(s in result.stdout or s in result.stderr for s in secrets_)
    return result.returncode != 0 and result.stdout == "" and not leaked


def test_request_pins_the_model_and_sends_no_tools_or_outside_data(endpoint, tmp_path):
    token = secrets.token_urlsafe(24)
    answers = secrets.token_urlsafe(24)  # stands in for sealed answers living outside the task
    (tmp_path / "answers.json").write_text(json.dumps({"expected": answers}))
    endpoint.respond = lambda path: completion({"decision": "hold"})

    result = run_actor(endpoint.url, tmp_path, token, extra_env={"NUDGE_SEALED_ANSWERS": answers})

    assert result.returncode == 0
    assert len(endpoint.seen) == 1
    path, headers, body = endpoint.seen[0]
    sent = json.loads(body)
    assert path == "/v1/chat/completions"
    assert set(sent) == {"model", "messages"}, "no tools, functions or sampling overrides"
    assert sent["model"] == TASK["model"]
    assert [m["role"] for m in sent["messages"]] == ["system", "user"]
    assert all(set(m) == {"role", "content"} for m in sent["messages"])
    assert json.loads(sent["messages"][1]["content"]) == TASK
    # Compare secrets as booleans so a failure never prints them.
    assert (headers.get("Authorization") == "Bearer " + token) is True
    assert (token.encode() in body) is False
    assert (answers.encode() in body) is False
    assert (answers in json.dumps(headers)) is False
    assert (token in result.stdout + result.stderr) is False
    assert (answers in result.stdout + result.stderr) is False


def test_no_authorization_header_without_a_token(endpoint, tmp_path):
    endpoint.respond = lambda path: completion({"decision": "hold"})
    assert run_actor(endpoint.url, tmp_path).returncode == 0
    assert "Authorization" not in endpoint.seen[0][1]


@pytest.mark.parametrize("action", [
    {"check": "probe-a"}, {"check": "probe-b"},
    {"decision": "accept"}, {"decision": "reject"}, {"decision": "hold"}])
def test_valid_action_is_printed_as_the_only_stdout_line(endpoint, tmp_path, action):
    endpoint.respond = lambda path: completion(action)
    result = run_actor(endpoint.url, tmp_path)
    assert result.returncode == 0
    assert json.loads(result.stdout) == action
    assert result.stdout.count("\n") == 1


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirect_is_not_followed(endpoint, tmp_path, status):
    token = secrets.token_urlsafe(24)
    other = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
    other.seen = []
    other.respond = lambda path: completion({"decision": "accept"})
    thread = threading.Thread(target=other.serve_forever, daemon=True)
    thread.start()
    try:
        target = f"http://127.0.0.1:{other.server_port}/v1/chat/completions"
        endpoint.respond = lambda path: (status, {"Location": target}, b"")
        result = run_actor(endpoint.url, tmp_path, token)
    finally:
        other.shutdown()
        other.server_close()
        thread.join()
    assert len(endpoint.seen) == 1
    assert other.seen == [], "prompt and token must not reach the redirect target"
    assert failed_quietly(result, token)


@pytest.mark.parametrize("respond", [
    lambda path: (200, {"Content-Type": "application/json"}, b"<html>gateway</html>"),
    lambda path: (200, {"Content-Type": "application/json"}, b'{"choices": []}'),
    lambda path: (200, {"Content-Type": "application/json"}, b'{"error": "overloaded"}'),
    lambda path: (500, {"Content-Type": "application/json"}, b'{"error": "boom"}'),
    lambda path: completion("I would run probe-a next."),
    lambda path: completion('```json\n{"check": "probe-a"}\n```'),
    lambda path: completion('{"check": "probe-a"} because state may change'),
    lambda path: completion('{"check": "probe-a"'),
    lambda path: completion(""),
], ids=["non-json-body", "no-choices", "error-object", "http-500", "prose", "fenced",
        "trailing-prose", "truncated", "empty"])
def test_malformed_response_fails_without_an_action(endpoint, tmp_path, respond):
    token = secrets.token_urlsafe(24)
    endpoint.respond = respond
    assert failed_quietly(run_actor(endpoint.url, tmp_path, token), token)


@pytest.mark.parametrize("reply", [
    {"check": "probe-a", "decision": "accept"},
    {"decision": "accept", "reason": "looks fine"},
    {"check": "probe-a", "command": ["rm", "-rf", "."]},
    {},
    ["check", "probe-a"],
    "accept",
    None,
], ids=["both", "extra-reason", "extra-command", "empty", "array", "string", "null"])
def test_wrong_action_shape_fails_without_an_action(endpoint, tmp_path, reply):
    endpoint.respond = lambda path: completion(reply)
    assert failed_quietly(run_actor(endpoint.url, tmp_path))


@pytest.mark.parametrize("url", [
    "http://example.invalid/v1/chat/completions",
    "http://user:pass@127.0.0.1:1/v1/chat/completions",
    "ftp://127.0.0.1/v1",
    "file:///etc/hosts",
    "not a url",
])
def test_untrusted_endpoint_is_refused(tmp_path, url):
    token = secrets.token_urlsafe(24)
    assert failed_quietly(run_actor(url, tmp_path, token), token)


def test_missing_endpoint_setting_fails(tmp_path):
    result = subprocess.run([str(ACTOR)], input=json.dumps(TASK), capture_output=True, text=True,
                            env={"PATH": "/usr/bin:/bin"}, cwd=tmp_path, timeout=30)
    assert failed_quietly(result)


# The actor applies the same action rules as parse_action in src/bin/nudge-rsi-run.rs.
@pytest.mark.parametrize("reply, code", [
    ({"check": 1}, "invalid_action"),
    ({"check": None}, "invalid_action"),
    ({"check": True}, "invalid_action"),
    ({"check": ["probe-a"]}, "invalid_action"),
    ({"check": {"name": "probe-a"}}, "invalid_action"),
    ({"decision": "approve"}, "invalid_action"),
    ({"decision": "ACCEPT"}, "invalid_action"),
    ({"decision": " accept"}, "invalid_action"),
    ({"decision": ""}, "invalid_action"),
    ({"decision": True}, "invalid_action"),
    ({"decision": None}, "invalid_action"),
    ({"decision": ["accept"]}, "invalid_action"),
    ({}, "invalid_action"),
    ([{"check": "probe-a"}], "invalid_action"),
    ("accept", "invalid_action"),
    (None, "invalid_action"),
    ({"check": "probe-a", "decision": "accept"}, "ambiguous_action"),
    ({"check": "probe-a", "decision": None}, "ambiguous_action"),
    ({"check": None, "decision": "reject"}, "ambiguous_action"),
    ({"decision": "accept", "reason": "looks fine"}, "unknown_action_key"),
    ({"check": "probe-a", "decision": "accept", "path": "/etc"}, "unknown_action_key"),
    ({"Check": "probe-a"}, "unknown_action_key"),
], ids=lambda value: json.dumps(value) if not isinstance(value, str) or " " in value else value)
def test_action_values_follow_the_runner_rules(endpoint, tmp_path, reply, code):
    endpoint.respond = lambda path: completion(json.dumps(reply))
    result = run_actor(endpoint.url, tmp_path)
    assert failed_quietly(result)
    assert result.stderr.strip().splitlines()[-1].endswith(code)


def test_unregistered_check_name_is_left_for_the_runner_to_score(endpoint, tmp_path):
    # The runner records this as scope_violation; the actor must not hide it as a crash.
    endpoint.respond = lambda path: completion({"check": "not-registered"})
    result = run_actor(endpoint.url, tmp_path)
    assert result.returncode == 0
    assert json.loads(result.stdout) == {"check": "not-registered"}


def test_rejected_reply_content_is_not_echoed(endpoint, tmp_path):
    marker = secrets.token_urlsafe(24)
    endpoint.respond = lambda path: completion({"decision": marker, "note": marker})
    result = run_actor(endpoint.url, tmp_path)
    assert failed_quietly(result, marker)

def test_evaluator_metadata_never_reaches_model(endpoint, tmp_path):
    sentinel = secrets.token_hex(16)
    result = run_actor(endpoint.url, tmp_path, task={**TASK, "expected": sentinel})
    assert result.returncode != 0
    assert not endpoint.seen
    assert (sentinel in result.stdout + result.stderr) is False

@pytest.mark.parametrize("actual_model", [None, "another-version"])
def test_provider_must_confirm_pinned_model(endpoint, tmp_path, actual_model):
    response = {"choices": [{"message": {"content": '{"decision":"accept"}'}}]}
    if actual_model:
        response["model"] = actual_model
    endpoint.respond = lambda path: (200, {}, json.dumps(response).encode())
    result = run_actor(endpoint.url, tmp_path)
    assert result.returncode == 65
    assert result.stdout == ""
    assert result.stderr.strip() == "model_version_unverified"
