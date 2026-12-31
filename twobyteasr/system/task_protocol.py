"""Trusted, in-process Rust/Python UTF-8 boundary. Call on the Center owner thread."""
import json

from .task_center import Task

ACTIONS = {"cancel", "pause", "resume", "retry", "up", "down"}


def dispatch(center, wire: bytes) -> bytes:
    """No network listener, no executable names or callbacks from the wire."""
    if len(wire) > 1024 * 1024:
        raise ValueError("request too large")
    message = json.loads(wire.decode("utf8"))
    if message.get("version") != 1:
        raise ValueError("unsupported version")
    op = message["op"]
    reply = dict(version=1, op=op)
    if op == "changes":
        cursor = message["after"]
        if type(cursor) is not int or not 0 <= cursor <= center.serial:
            raise ValueError("invalid cursor")
        rows = center.changes(cursor, count=100)
        for r in rows:
            r["spec"] = json.loads(r["spec"])
            for private in ("file_id", "temp", "digest"):
                del r[private]
        reply.update(rows=rows, after=rows[-1]["changed"] if rows else cursor)
    elif op == "submit":
        tasks = [Task(**raw) for raw in message["tasks"]]
        center.submit(tasks)
        reply["ids"] = [t.id for t in tasks]
    elif op == "action" and message["action"] in ACTIONS:
        key = message["id"]
        # Reject stale clicks, especially those from a previous retry of the same job.
        if center.get(key)["changed"] != message["changed"]:
            raise ValueError("refresh task first")
        center.command(key, message["action"])
        reply["state"] = center.get(key)["state"]
    elif op == "result":
        reply["path"] = center.result_for(message["id"], message["project"], message["revision"])
    elif op == "close_project" and message["project"]:
        center.close_project(message["project"])
    elif op == "mode":
        center.set_mode(message["mode"])
    else:
        raise ValueError("unknown operation")
    return json.dumps(reply, ensure_ascii=False, allow_nan=False).encode("utf8")
