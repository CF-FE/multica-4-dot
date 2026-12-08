"""Read one JSON case and write one JSON result."""

import argparse
import json
import os
from pathlib import Path
import sys

from . import (
    DEFAULT_MODEL, DEFAULT_REASONING_EFFORT, JudgeConfig,
    _Failure, _REASONING_EFFORTS, _judge,
)

_PROVIDER_KEY = "DECISION_SERVICE_OPENAI_API_KEY"
_PROVIDER_KEY_FILE = _PROVIDER_KEY + "_FILE"


def _host_api_key():
    if _PROVIDER_KEY in os.environ:
        return os.environ[_PROVIDER_KEY]
    if credential_file := os.environ.get(_PROVIDER_KEY_FILE):
        try:
            return Path(credential_file).read_text(encoding="utf-8").rstrip("\r\n")
        except (OSError, ValueError) as exc:
            raise _Failure("invalid_config", f"Could not read the credential configured by {_PROVIDER_KEY_FILE}.") from exc
    raise _Failure("invalid_config", f"Set {_PROVIDER_KEY} or {_PROVIDER_KEY_FILE}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", help="UTF-8 JSON file or - for stdin")
    parser.add_argument("--endpoint", required=True, help="Full Chat Completions URL")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Model ID (default: {DEFAULT_MODEL})")
    parser.add_argument(
        "--reasoning-effort", choices=_REASONING_EFFORTS,
        help=f"Reasoning effort (default for {DEFAULT_MODEL}: {DEFAULT_REASONING_EFFORT})",
    )
    parser.add_argument("--timeout-seconds", type=float, required=True)
    parser.add_argument("--max-output-tokens", type=int, required=True)
    parser.add_argument("--max-request-bytes", type=int, required=True)
    parser.add_argument("--remaining-requests", type=int, choices=(0, 1), required=True)
    args = parser.parse_args()
    case_json = None
    api_key = ""
    local_error = None
    try:
        if args.max_request_bytes < 1:
            raise _Failure("invalid_config", "Set a positive request byte cap.")
        if args.case == "-":
            case_json = sys.stdin.buffer.read(args.max_request_bytes + 1)
        else:
            with Path(args.case).open("rb") as case_file:
                case_json = case_file.read(args.max_request_bytes + 1)
        if len(case_json) > args.max_request_bytes:
            raise _Failure("budget_exhausted", "The case input exceeds max_request_bytes.")
        if args.remaining_requests:
            api_key = _host_api_key()
    except OSError as exc:
        local_error = _Failure("invalid_case", f"Could not read the case input ({exc.strerror or 'I/O error'}).")
    except _Failure as exc:
        local_error = exc
    reasoning_effort = args.reasoning_effort
    if reasoning_effort is None and args.model == DEFAULT_MODEL:
        reasoning_effort = DEFAULT_REASONING_EFFORT
    config = JudgeConfig(
        endpoint=args.endpoint,
        api_key=api_key,
        model=args.model,
        timeout_seconds=args.timeout_seconds,
        max_output_tokens=args.max_output_tokens,
        max_request_bytes=args.max_request_bytes,
        remaining_requests=args.remaining_requests,
        reasoning_effort=reasoning_effort,
    )
    result = _judge(config, case_json=case_json, local_error=local_error)
    print(json.dumps(result, ensure_ascii=True))
    return 2 if result["error"] else 0


if __name__ == "__main__":
    sys.exit(main())
