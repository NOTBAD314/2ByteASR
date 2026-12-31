"""Minimal synchronous transport demo. Run in a worker, never in a Qt paint handler."""
import json
import subprocess
import sys

base = {"revision": 0, "head": "base"}
requests = [
    dict(base, op="page", offset=5000),
    dict(base, op="at", ms=5000020),
    dict(base, op="panel", id="c0"),
    dict(base, op="replace", id="c5000", **{"from": "灣", "to": "北"}),
    dict(base, op="locate", id="c5000"),
    dict(revision=1, head="e1", op="find", text="台北"),
    dict(revision=1, head="e1", op="locate", id="c5000"),
]
# Pipelined here for a deterministic smoke test. In an app adopt the returned
# stamp only after success. Discard replies from a previous project/session.
payload = "".join(json.dumps(q) + "\n" for q in requests)
result = subprocess.run([sys.argv[1], "serve"], input=payload, capture_output=True,
                        text=True, encoding="utf8", timeout=30, check=True)
page, active, panel, change, stale, search, location = map(json.loads, result.stdout.splitlines())
assert len(page["data"]) == 64 and active["data"] == page["data"][:1]
assert panel["data"]["row"]["_receipt"]["words"][0]["id"] == "a"
assert change["data"]["ranks"] == [5000, 5001] and "error" in stale
assert search["data"] == ["c5000"] and location["data"][0] == 5000
assert location["data"][1]["text"] == "臺北"
print("64 rows, 1 active, 1 panel, 1 changed, stale rejected, original ID located")
