"""Request-scoped speaker identities and timestamp-based MOSS fusion."""
import copy
import json
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


def save_speaker_evidence(root, name, payload):
    if not root:
        return
    path = Path(root)
    path.mkdir(parents=True, exist_ok=True)
    (path / (name + ".json")).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def public_request(endpoint, **fields):
    url = urlsplit(endpoint.get("url", ""))
    return {"model": endpoint.get("model"), "protocol": endpoint.get("protocol"),
            "url": urlunsplit((url.scheme, url.netloc.rsplit('@', 1)[-1], url.path, "", "")), **fields}


def scope_request_speakers(rows, request_index, request_count):
    result = copy.deepcopy(rows)
    for row in result:
        speaker = row.get("speaker")
        row["speaker_evidence"] = {"local_speaker": speaker, "request_index": request_index,
            "scope": "request", "identity_confirmed": False,
            "granularity": "provider_phrase" if speaker is not None else "unavailable"}
        if speaker is not None and request_count > 1:
            row["speaker"] = f"R{request_index + 1:03d}_{speaker}"
        elif speaker is not None:
            # Provider speaker 0 is a real label; reserve S00 for unassigned.
            row["speaker"] = f"API_{speaker}"
        elif speaker is None:
            row["speaker"] = "S00"
    return result


def fuse_moss_speakers(references, moss_rows):
    """Keep API text and simultaneous rows; split only with real word timing.

    Conflicting acoustic evidence remains unassigned. Majority voting on an
    entire long sentence would erase short replies from another speaker.
    """
    output = []
    for row in references:
        words = row.get("tokens") or []
        groups = []
        for unit in words or [row]:
            start, end = float(unit["start"]), float(unit["end"])
            spans = {}
            for moss in moss_rows:
                overlap = max(0., min(end,float(moss["end"]))-max(start,float(moss["start"])))
                if overlap > 0:
                    key = str(moss.get("speaker") or "S00")
                    spans[key] = max(spans.get(key,0.),overlap)
            strong = [s for s,seconds in spans.items() if seconds >= .5*max(.001,end-start)]
            certain = len(strong) == 1 and (bool(words) or len(spans) == 1)
            speaker = strong[0] if certain else "S00"
            key = (speaker, tuple(sorted(spans)) if not certain else ())
            if not groups or groups[-1][0] != key:
                groups.append((key,[]))
            groups[-1][1].append(unit)
        for (speaker,candidates), units in groups:
            item = copy.deepcopy(row)
            item.update(start=min(float(w["start"]) for w in units),
                        end=max(float(w["end"]) for w in units),speaker=speaker)
            if words:
                item["tokens"] = copy.deepcopy(units)
                item["text"] = "".join(str(w.get("text") or w.get("word") or "") for w in units)
            item["speaker_evidence"] = {"source":"moss", "candidates":list(candidates),
                                       "needs_confirmation":bool(candidates) or speaker == "S00"}
            output.append(item)
    return output
