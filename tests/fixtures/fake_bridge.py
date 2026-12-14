"""Tiny JSONL test helper used to exercise the Python bridge client."""

import json
import sys


for raw in sys.stdin.buffer:
    try:
        request = json.loads(raw.decode("utf-8"))
    except Exception:
        continue
    operation = request.get("op")
    if operation == "fail":
        response = {
            "protocol_version": 1,
            "request_id": request.get("request_id"),
            "ok": False,
            "error": {"code": "test_error", "message": "Test operation failed."},
        }
    elif operation == "capabilities":
        response = {
            "protocol_version": 1,
            "request_id": request.get("request_id"),
            "ok": True,
            "result": {"protocol_version": 1, "bridge_version": "test"},
        }
    elif operation == "account_list":
        response = {
            "protocol_version": 1,
            "request_id": request.get("request_id"),
            "ok": True,
            "result": {"accounts": [], "selected_fingerprint": None},
        }
    else:
        response = {
            "protocol_version": 1,
            "request_id": request.get("request_id"),
            "ok": True,
            "result": {"operation": operation},
        }
    sys.stdout.write(json.dumps(response, separators=(",", ":")) + "\n")
    sys.stdout.flush()
    if operation == "shutdown":
        break
