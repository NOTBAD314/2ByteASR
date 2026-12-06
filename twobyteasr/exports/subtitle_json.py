"""Pretty UTF-8 for subtitle records whose public schema contains strings and integers."""
import json

try:
    import orjson
except ImportError:
    orjson = None


def pretty_record(record):
    if orjson is not None:
        try:
            return orjson.dumps(record, option=orjson.OPT_INDENT_2).decode("utf-8")
        except (TypeError, ValueError):
            pass
    return json.dumps(record, ensure_ascii=False, indent=2)
