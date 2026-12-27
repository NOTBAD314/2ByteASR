"""What every version's project format is, read from its source without running it."""
from __future__ import annotations

import ast
import hashlib
import json
import re
from pathlib import Path

RECORDS = ("SubtitleProject", "StudioMedia", "MediaAsset", "VideoTransform", "VideoClip", "VideoTrack", "AudioClip",
           "AudioTrack", "AVTrackGroup", "StudioCue", "StudioSpeaker", "SubtitleStyle")
# ``edit_sequence`` has records of its own, in another module, read key by key: what is not listed there is dropped.
SEQUENCE = ("EditSequence", "VideoSegment", "HighlightCandidate", "TimelineMarker")
# What a value goes through between the file and the window. A change here can change data without a new field.
RULES = ("from_dict", "to_dict", "load_project", "save_project", "normalize_clip_effects",
         "_repair_primary_media_contract", "_ensure_linked_av_contract", "default_style", "default_effects",
         "project_backup_path")
_KEY = re.compile(r"""["']([A-Za-z_][A-Za-z0-9_]{2,60})["']""")


def project_module(root: Path) -> Path:
    for place in ("twobyteasr/projects/studio_project.py", "twobyteasr/studio_project.py"):
        if (root / place).is_file():
            return root / place
    raise FileNotFoundError(root)


def sequence_module(root: Path) -> Path:
    return next((root / "twobyteasr").rglob("studio_edit_sequence.py"))


def _plain(node) -> str:
    """The code of a function without its comments, docstrings and line numbers."""
    node = ast.parse(ast.unparse(node)).body[0]
    if ast.get_docstring(node):
        node.body = node.body[1:] or [ast.Pass()]
    # A module that moved to another package is no change of a rule.
    return re.sub(r"from \.+[\w.]* import", "from . import", ast.unparse(node))


def describe(root: Path) -> dict:
    tree = ast.parse(project_module(root).read_text(encoding="utf-8"))
    records, rules, constants = {}, {}, {}
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name in RECORDS:
            fields = {}
            for item in node.body:
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    fields[item.target.id] = [ast.unparse(item.annotation),
                                              ast.unparse(item.value) if item.value is not None else None]
                elif isinstance(item, ast.FunctionDef) and item.name in ("validate", "from_dict", "to_dict"):
                    rules[f"{node.name}.{item.name}"] = _plain(item)
            records[node.name] = fields
        elif isinstance(node, ast.FunctionDef) and node.name in RULES:
            rules[node.name] = _plain(node)
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id.startswith("PROJECT_") and isinstance(node.value, ast.Constant):
            constants[node.targets[0].id] = node.value.value
    for node in ast.parse(sequence_module(root).read_text(encoding="utf-8")).body:
        if isinstance(node, ast.ClassDef) and node.name in SEQUENCE:
            records[node.name] = {item.target.id: [ast.unparse(item.annotation),
                                                   ast.unparse(item.value) if item.value is not None else None]
                                  for item in node.body
                                  if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)}
    return dict(records=records, constants=constants,
                rules={name: hashlib.sha256(text.encode()).hexdigest()[:12] for name, text in rules.items()},
                rule_text=rules)


def words(root: Path) -> dict[str, list]:
    """Every quoted name in the program and the files it stands in, kept beside the tree after the first reading."""
    kept = root / ".words.json"
    if kept.is_file() and root.parent.name == "sources":
        return json.loads(kept.read_text(encoding="utf-8"))
    found: dict[str, set] = {}
    for path in (root / "twobyteasr").rglob("*.py"):
        for word in set(_KEY.findall(path.read_text(encoding="utf-8", errors="replace"))):
            found.setdefault(word, set()).add(path.name)
    result = {word: sorted(files) for word, files in found.items()}
    if root.parent.name == "sources":            # a tree of ours, not one the caller named
        kept.write_text(json.dumps(result), encoding="utf-8")
    return result


def differences(before: dict, after: dict) -> list[dict]:
    result = []
    for record in RECORDS + SEQUENCE:
        old, new = before["records"].get(record, {}), after["records"].get(record, {})
        for name in new.keys() - old.keys():
            result.append(dict(kind="added", record=record, field=name, type=new[name][0], default=new[name][1]))
        for name in old.keys() - new.keys():
            result.append(dict(kind="removed", record=record, field=name, type=old[name][0], default=old[name][1]))
        for name in old.keys() & new.keys():
            if old[name][0] != new[name][0]:
                result.append(dict(kind="type", record=record, field=name, before=old[name][0], after=new[name][0]))
            if old[name][1] != new[name][1]:
                result.append(dict(kind="default", record=record, field=name, before=old[name][1], after=new[name][1]))
    for name in before["rules"].keys() | after["rules"].keys():
        if before["rules"].get(name) != after["rules"].get(name):
            result.append(dict(kind="rule", record="", field=name))
    for name in before["constants"].keys() | after["constants"].keys():
        if before["constants"].get(name) != after["constants"].get(name):
            result.append(dict(kind="constant", record="", field=name, before=before["constants"].get(name),
                               after=after["constants"].get(name)))
    return sorted(result, key=lambda row: (row["kind"], row["record"], row["field"]))


def history(sources) -> dict:
    """The descriptions of all sources and every difference between neighbours."""
    described = {source.name: describe(source.root) for source in sources}
    names = list(described)
    return dict(versions=names, described=described,
                steps=[dict(before=a, after=b, changes=differences(described[a], described[b]))
                       for a, b in zip(names, names[1:])])


# Keys of the open maps and of a clip's effects: no record lists them, so the first version whose code names one is
# the evidence. What users see behind them stands in FORMAT_HISTORY.md.
KEYS = dict(
    studio_state="""bilingual subtitle_track_mode caption_timeline clip_transitions cue_statuses locked_cue_ids
        locked_speakers manual_caption_text term_word_overrides audio_track_gain_db speaker_track_order project_name
        editor_branch_journal_v1 speaker_roles danmaku_binding math_formulas default_video_transition_look
        show_speaker_names caption_global_link speaker_audio_sources speaker_labels link_imports
        glossary_proofread_decisions glossary_proofread_review intentional_empty_sources asr_replacement_receipts
        project_gain_db chapters background_lyrics segmentation_review_records speaker_categories sound_event_notes
        mission_plan rough_cut_marks rough_cut_intervals series_binding audio_keyframes audio_stem_replacements
        canvas_background object_masks nestedSequences chapter_bar punctuation""",
    generation_metadata="""translations translation_records speaker_names speaker_recovery language subtitle_output
        highlight_analysis script_match segmentation_source_spans speech_coverage independent_asr_runs
        source_glossary_enabled translation_terminology translation_style translation_mode range_recognitions""",
    effects="blendMode chromaKey pip_keyframes redactions lut layer3d camera3d puppet contentLayer lottie",
    file="recognition_evidence_files autosave_overlay")


def first_known(sources, keys) -> dict:
    """For each key: the first and the last version whose code names it, and where."""
    seen = {}
    for source in sources:
        have = words(source.root)
        for key in keys:
            if key in have:
                seen.setdefault(key, dict(first=source.name, files=have[key][:3]))
                seen[key]["last"] = source.name
    return seen


def known_keys(sources) -> dict:
    result = {}
    for group, names in KEYS.items():
        for key, row in first_known(sources, names.split()).items():
            result[key] = dict(group=group, **row)
    return result


if __name__ == "__main__":
    import sys
    from . import sources
    chosen = sources.select()
    if "--write" in sys.argv:
        Path(__file__).with_name("first_known.json").write_text(
            json.dumps(known_keys(chosen), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for step in history(chosen)["steps"]:
        typed = [row for row in step["changes"] if row["kind"] != "rule"]
        rules = [row["field"] for row in step["changes"] if row["kind"] == "rule"]
        if typed or rules:
            print(step["after"], "欄位：", "、".join(f"{row['kind']} {row['record']}.{row['field']}" for row in typed) or "無",
                  "｜規則：", "、".join(rules) or "無")
