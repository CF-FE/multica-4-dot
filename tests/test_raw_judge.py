from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest
from uuid import uuid4

from raw_judge import JudgeConfig, judge


CASE = {
    "question": "第二次补交带来了什么此前没有的信息？",
    "as_of": "2026-11-21T12:23:41+08:00",
    "evidence": [
        {"id": "handoff-1", "text": "第一次补交给出了两份原回执内容。"},
        {"id": "handoff-2", "text": "第二次补交增加了 event_json 包装格式。"},
    ],
    "candidate_labels": ["新增格式", "原样重发"],
}
KEY_ENV = "DECISION_SERVICE_OPENAI_API_KEY"
KEY_FILE_ENV = KEY_ENV + "_FILE"
ANSWER = {
    "status": "answered",
    "conclusion": "新增了 event_json 包装格式。",
    "evidence_ids": ["handoff-1", "handoff-2"],
    "missing_information": [],
}


def completion(answer=ANSWER, *, finish_reason="stop", refusal=None):
    return {
        "model": "fake-model-build",
        "usage": {"prompt_tokens": 42, "completion_tokens": 11, "total_tokens": 53},
        "choices": [{
            "finish_reason": finish_reason,
            "message": {"content": json.dumps(answer), "refusal": refusal},
        }],
    }


class RawJudgeTest(unittest.TestCase):
    def setUp(self):
        self.received = []
        self.body = completion()
        self.http_status = 200
        self.delay = 0
        self.drip = False
        self.disconnect = False
        fixture = self

        class Endpoint(BaseHTTPRequestHandler):
            def do_POST(self):
                request = self.rfile.read(int(self.headers["Content-Length"]))
                fixture.received.append((self.path, self.headers.get("Authorization"), request))
                if fixture.disconnect:
                    return
                time.sleep(fixture.delay)
                body = fixture.body
                if not isinstance(body, bytes):
                    body = json.dumps(body).encode()
                try:
                    self.send_response(fixture.http_status)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Location", "/unexpected")
                    self.end_headers()
                    if fixture.drip:
                        for value in body:
                            time.sleep(0.03)
                            self.wfile.write(bytes([value]))
                    else:
                        self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
        server_thread = Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        server_thread.start()
        self.addCleanup(server_thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.config = JudgeConfig(
            endpoint=f"http://127.0.0.1:{self.server.server_port}/v1/chat/completions",
            api_key=uuid4().hex,
            model="chosen-model",
            timeout_seconds=2,
            max_output_tokens=128,
            max_request_bytes=4096,
            remaining_requests=1,
        )

    def test_actual_request_is_fresh_and_sends_only_the_current_case(self):
        os.environ["RAW_JUDGE_TEST_PARENT_CONTEXT"] = "marker-in-parent"
        self.addCleanup(os.environ.pop, "RAW_JUDGE_TEST_PARENT_CONTEXT")
        scoring_receipt = {"id": "future", "text": "marker-in-future-receipt"}
        prior = {**CASE, "question": "marker-in-previous-case"}
        judge(prior, self.config)
        result = judge(CASE, self.config)
        path, authorization, raw = self.received[-1]
        request = json.loads(raw)
        self.assertEqual(len(self.received), 2)
        self.assertEqual((path, authorization), ("/v1/chat/completions", f"Bearer {self.config.api_key}"))
        self.assertEqual(request["model"], "chosen-model")
        self.assertEqual(request["max_completion_tokens"], 128)
        self.assertEqual(set(request), {"model", "messages", "max_completion_tokens", "store", "stream"})
        self.assertFalse(request["store"])
        self.assertFalse(request["stream"])
        self.assertEqual([message["role"] for message in request["messages"]], ["system", "user"])
        self.assertEqual(json.loads(request["messages"][1]["content"]), CASE)
        for marker in (b"marker-in-parent", b"marker-in-previous-case", scoring_receipt["text"].encode()):
            self.assertNotIn(marker, raw)
        self.assertEqual(result["answer"], ANSWER)
        record = result["record"]
        self.assertEqual(record["requested_model"], "chosen-model")
        self.assertEqual(record["returned_model"], "fake-model-build")
        self.assertEqual(record["usage"]["total_tokens"], 53)
        self.assertIn("prompt_revision", record)
        self.assertRegex(record["input_sha256"], r"^[0-9a-f]{64}$")
        self.assertGreaterEqual(record["elapsed_ms"], 0)
        self.assertNotIn(CASE["question"], json.dumps(record, ensure_ascii=False))
        self.assertNotIn(self.config.api_key, repr(self.config))

    def test_budget_and_invalid_input_stop_before_network(self):
        for config, case, expected in [
            (replace(self.config, remaining_requests=0), CASE, "budget_exhausted"),
            (replace(self.config, remaining_requests=2), CASE, "invalid_config"),
            (replace(self.config, max_request_bytes=1), CASE, "budget_exhausted"),
            (replace(self.config, max_output_tokens=0), CASE, "invalid_config"),
            (replace(self.config, timeout_seconds=float("nan")), CASE, "invalid_config"),
            (replace(self.config, api_key=""), CASE, "invalid_config"),
            (replace(self.config, reasoning_effort="typo"), CASE, "invalid_config"),
            (self.config, {**CASE, "as_of": "yesterday"}, "invalid_case"),
            (self.config, {**CASE, "api_key": "in-case"}, "invalid_case"),
            (self.config, {**CASE, "future_receipt": "marker-in-future-receipt"}, "invalid_case"),
            (self.config, {**CASE, "evidence": [CASE["evidence"][0]] * 2}, "invalid_case"),
        ]:
            with self.subTest(expected=expected, case_fields=list(case)):
                result = judge(case, config)
                self.assertEqual(result["error"]["code"], expected)
                self.assertEqual(result["record"]["attempts"], 0)
        self.assertEqual(self.received, [])

    def test_insufficient_evidence_is_a_judgment_even_with_no_excerpts(self):
        self.body = completion({
            "status": "insufficient_evidence",
            "conclusion": "当前无法比较。",
            "evidence_ids": [],
            "missing_information": ["需要两次交接原文。"],
        })
        self.body.pop("usage")
        self.body.pop("model")
        result = judge({**CASE, "evidence": []}, self.config)
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertIsNone(result["error"])
        self.assertIsNone(result["record"]["returned_model"])
        self.assertIsNone(result["record"]["usage"]["prompt_tokens"])
        self.assertIsNone(result["record"]["cost"])

    def test_comparison_without_first_handoff_preserves_evidence_gap(self):
        self.body = completion({
            "status": "insufficient_evidence",
            "conclusion": "只知道第二次补交包含包装格式。",
            "evidence_ids": ["handoff-2"],
            "missing_information": ["第一次补交内容"],
        })
        result = judge({**CASE, "evidence": CASE["evidence"][1:]}, self.config)
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(result["answer"]["missing_information"], ["第一次补交内容"])
        self.assertEqual(len(self.received), 1)

    def test_records_provider_usage_that_exceeds_the_requested_output_cap(self):
        result = judge(CASE, replace(self.config, max_output_tokens=10))
        self.assertEqual(result["error"]["code"], "output_budget_exceeded")
        self.assertEqual(result["record"]["usage"]["completion_tokens"], 11)
        self.assertEqual(len(self.received), 1)

    def test_output_failures_have_distinct_diagnostics_and_keep_usage(self):
        malformed = completion()
        malformed["choices"][0]["message"]["content"] = "the result is not JSON"
        cases = [
            (completion({**ANSWER, "evidence_ids": ["future"]}), "invalid_evidence_reference"),
            (completion({**ANSWER, "evidence_ids": []}), "invalid_output"),
            (completion({**ANSWER, "status": "approved"}), "invalid_output"),
            (completion({**ANSWER, "execute": True}), "invalid_output"),
            (completion("a JSON string, not an answer object"), "invalid_output"),
            (malformed, "invalid_output"),
            (completion(refusal="secret provider text"), "model_refusal"),
            (completion(finish_reason="content_filter"), "model_refusal"),
            (completion(finish_reason="length"), "output_truncated"),
        ]
        for index, (self.body, code) in enumerate(cases, 1):
            with self.subTest(code=code):
                result = judge(CASE, self.config)
                self.assertEqual(result["error"]["code"], code)
                self.assertIsNone(result["answer"])
                self.assertEqual(result["record"]["usage"]["total_tokens"], 53)
                self.assertNotIn("secret provider text", str(result))
                self.assertEqual(len(self.received), index)

    def test_http_refusals_are_never_retried_or_redirected(self):
        self.body = self.config.api_key.encode()
        statuses = [(401, "authentication_failed"), (403, "authentication_failed"),
                    (429, "rate_limited"), (404, "endpoint_or_model_unavailable"),
                    (503, "http_error"), (307, "http_error")]
        for index, (self.http_status, code) in enumerate(statuses, 1):
            result = judge(CASE, self.config)
            self.assertEqual(result["error"]["code"], code)
            self.assertEqual(result["error"]["http_status"], self.http_status)
            self.assertEqual(result["record"]["attempts"], 1)
            self.assertIsNone(result["record"]["cost"])
            self.assertNotIn(self.config.api_key, str(result))
            self.assertEqual(len(self.received), index)

    def test_timeout_and_disconnect_preserve_attempt_and_unknown_usage(self):
        self.delay = 0.4
        config = replace(self.config, timeout_seconds=0.15)
        result = judge(CASE, config)
        self.assertEqual(result["error"]["code"], "timeout")
        self.assertEqual(result["record"]["attempts"], 1)
        self.assertIsNone(result["record"]["usage"]["total_tokens"])
        self.assertIsNone(result["record"]["cost"])
        self.assertEqual(len(self.received), 1)
        self.disconnect = True
        result = judge(CASE, self.config)
        self.assertEqual(result["error"]["code"], "connection_failed")
        self.assertEqual(len(self.received), 2)

    def test_timeout_applies_even_when_response_keeps_dripping_bytes(self):
        self.drip = True
        result = judge(CASE, replace(self.config, timeout_seconds=0.15))
        self.assertEqual(result["error"]["code"], "timeout")
        self.assertEqual(result["record"]["attempts"], 1)
        self.assertLess(result["record"]["elapsed_ms"], 1000)
        self.assertEqual(len(self.received), 1)

    def test_bad_endpoint_envelope_and_oversized_body(self):
        for self.body, expected in [
            (b"not JSON", "invalid_response"),
            (b"\xff", "invalid_response"),
            ({"choices": [], "model": "fake", "usage": {"total_tokens": 7}}, "invalid_response"),
            (b"x" * (1024 * 1024 + 1), "response_too_large"),
        ]:
            result = judge(CASE, self.config)
            self.assertEqual(result["error"]["code"], expected)
            self.assertEqual(result["record"]["attempts"], 1)
            if isinstance(self.body, dict):
                self.assertEqual(result["record"]["usage"]["total_tokens"], 7)

    def test_cli_file_and_stdin_share_library_semantics(self):
        expected = judge(CASE, self.config)
        serialize = json.dumps(CASE, ensure_ascii=False)
        with TemporaryDirectory() as directory:
            case_file = Path(directory) / "case.json"
            case_file.write_text(serialize, encoding="utf-8")
            for source in (str(case_file), "-"):
                completed = self.call_cli(source, stdin=serialize)
                self.assertEqual(completed.returncode, 0, completed.stderr)
                actual = json.loads(completed.stdout)
                self.assertEqual(actual["answer"], expected["answer"])
                self.assertEqual(actual["status"], expected["status"])
                for field in ("input_sha256", "usage", "requested_model", "returned_model"):
                    self.assertEqual(actual["record"][field], expected["record"][field])
        self.assertEqual(len(self.received), 3)

    def test_cli_bad_json_returns_one_result_and_does_not_call_endpoint(self):
        completed = self.call_cli("-", stdin='{"question":')
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(json.loads(completed.stdout)["error"]["code"], "invalid_case")
        self.assertEqual(self.received, [])

    def test_cli_oversize_input_uses_the_request_budget(self):
        too_large = "x" * 4097
        with TemporaryDirectory() as directory:
            case_file = Path(directory) / "case.json"
            case_file.write_text(too_large, encoding="utf-8")
            for source in ("-", str(case_file)):
                with self.subTest(source=source):
                    completed = self.call_cli(source, stdin=too_large, credentials={})
                    self.assertEqual(completed.returncode, 2)
                    result = json.loads(completed.stdout)
                    self.assertEqual(result["error"]["code"], "budget_exhausted")
                    self.assertEqual(result["record"]["attempts"], 0)
        self.assertEqual(self.received, [])

    def test_cli_refuses_duplicate_json_members(self):
        completed = self.call_cli("-", stdin='{"question":"a","question":"b"}')
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(json.loads(completed.stdout)["error"]["code"], "invalid_case")
        self.assertEqual(self.received, [])

    def test_cli_provider_credential_file_and_model_defaults(self):
        with TemporaryDirectory() as directory:
            credential_file = Path(directory) / "provider"
            credential_file.write_text(self.config.api_key + "\r\n", encoding="utf-8")
            completed = self.call_cli(
                "-", stdin=json.dumps(CASE), model=None, credentials={KEY_FILE_ENV: str(credential_file)}
            )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(completed.stdout)
        self.assertEqual(result["record"]["requested_model"], "gpt-6.2-sol")
        self.assertEqual(result["record"]["requested_reasoning_effort"], "medium")
        self.assertEqual(result["record"]["returned_model"], "fake-model-build")
        self.assertNotIn(self.config.api_key, completed.stdout + completed.stderr)
        self.assertEqual(len(self.received), 1)
        _, authorization, body = self.received[0]
        self.assertEqual(authorization, f"Bearer {self.config.api_key}")
        self.assertEqual(json.loads(body)["model"], "gpt-6.2-sol")
        self.assertEqual(json.loads(body)["reasoning_effort"], "medium")

    def test_cli_prefers_provider_env_and_honors_explicit_reasoning_effort(self):
        with TemporaryDirectory() as directory:
            missing_file = str(Path(directory) / "missing")
            completed = self.call_cli(
                "-", stdin=json.dumps(CASE), reasoning_effort="low",
                credentials={KEY_ENV: self.config.api_key, KEY_FILE_ENV: missing_file},
            )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        _, authorization, body = self.received[0]
        self.assertEqual(authorization, f"Bearer {self.config.api_key}")
        self.assertEqual(json.loads(body)["model"], self.config.model)
        self.assertEqual(json.loads(body)["reasoning_effort"], "low")

    def test_cli_missing_or_unreadable_provider_credential_fails_before_request(self):
        with TemporaryDirectory() as directory:
            missing_file = str(Path(directory) / "missing")
            for credentials in ({}, {KEY_FILE_ENV: missing_file}):
                completed = self.call_cli("-", stdin=json.dumps(CASE), credentials=credentials)
                self.assertEqual(completed.returncode, 2)
                result = json.loads(completed.stdout)
                self.assertEqual(result["error"]["code"], "invalid_config")
                self.assertIn(KEY_FILE_ENV, result["error"]["message"])
                self.assertNotIn(missing_file, completed.stdout + completed.stderr)
        self.assertEqual(self.received, [])

    def test_cli_zero_budget_does_not_need_provider_credential(self):
        completed = self.call_cli("-", stdin=json.dumps(CASE), credentials={}, remaining_requests=0)
        self.assertEqual(completed.returncode, 2)
        result = json.loads(completed.stdout)
        self.assertEqual(result["error"]["code"], "budget_exhausted")
        self.assertEqual(result["record"]["attempts"], 0)
        self.assertEqual(self.received, [])

    @unittest.skipUnless(shutil.which("sh") and shutil.which("shasum"), "release build needs sh and shasum")
    def test_packaged_cli_preserves_error_exit_code(self):
        root = Path(__file__).resolve().parents[1]
        with TemporaryDirectory() as directory:
            release = Path(directory) / "release"
            subprocess.run(
                ["sh", root / "deployment/raw-judge/build-release.sh", release],
                check=True, capture_output=True, timeout=10,
            )
            completed = subprocess.run([
                sys.executable, "-IB", release / "raw-judge.pyz", "-",
                "--endpoint", self.config.endpoint, "--timeout-seconds", "2",
                "--max-output-tokens", "128", "--max-request-bytes", "4096", "--remaining-requests", "0",
            ], input=json.dumps(CASE), text=True, capture_output=True, timeout=10)
            self.assertEqual(completed.returncode, 2, completed.stderr)
            result = json.loads(completed.stdout)
            self.assertEqual(result["error"]["code"], "budget_exhausted")
            self.assertEqual(result["record"]["attempts"], 0)
        self.assertEqual(self.received, [])

    def call_cli(
        self, source, *, stdin, model="chosen-model", reasoning_effort=None,
        credentials=None, remaining_requests=1,
    ):
        command = [
            sys.executable, "-B", "-m", "raw_judge", source,
            "--endpoint", self.config.endpoint,
            "--timeout-seconds", "2", "--max-output-tokens", "128",
            "--max-request-bytes", "4096", "--remaining-requests", str(remaining_requests),
        ]
        if model is not None:
            command.extend(("--model", model))
        if reasoning_effort is not None:
            command.extend(("--reasoning-effort", reasoning_effort))
        env = {name: value for name, value in os.environ.items() if name not in (KEY_ENV, KEY_FILE_ENV)}
        env.update({KEY_ENV: self.config.api_key} if credentials is None else credentials)
        return subprocess.run(
            command, input=stdin, text=True, capture_output=True, timeout=5, env=env,
        )


if __name__ == "__main__":
    unittest.main()
