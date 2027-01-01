"""Lossless MOSS candidate inventory and offline, user-confirmed track recovery.

This service never runs an ASR model or a provider. The original MOSS rows and
existing edited cues are retained in the project's extensible metadata.
"""
from __future__ import annotations

import bisect
import copy
import hashlib
import json
import math
import os
from dataclasses import asdict
from pathlib import Path


def candidate_labels(rows):
    return sorted({str(row.get("speaker") or "S00") for row in rows})


def candidate_statistics(rows):
    from ..projects.speaker_organization import utterance_counts
    counts=utterance_counts(rows)
    result, by_label = [], {}
    for row in rows:                # once: some recordings come back with 140 labels
        by_label.setdefault(str(row.get("speaker") or "S00"), []).append(row)
    for label in sorted(by_label):
        selected = by_label[label]
        intervals = sorted((float(row["start"]), float(row["end"])) for row in selected)
        # Persistence is a review signal, never proof of a human identity.
        result.append({
            "label": label, "segments": len(selected),
            "utterances": counts.get(label,0),
            "seconds": round(sum(end - start for start, end in intervals), 3),
            "first": intervals[0][0], "last": max(end for _, end in intervals),
            "intervals": intervals,
            "sustained": counts.get(label,0)>10,
            "needs_identity_review": counts.get(label,0)<=10,
        })
    return result


def selected_display_mapping(snapshot, roles, project=None):
    """Presentation only. Raw MOSS labels and cached speaker fields never change."""
    from ..projects.speaker_names import default_names
    labels = [row['label'] for row in sorted(candidate_statistics(snapshot['raw_segments']), key=lambda row: row['first'])]
    mapping = dict(snapshot.get('display_labels', {}))
    if project is not None:
        mapping.update({s.id:s.name for s in project.speakers})
    mapping.update(default_names([label for label in labels if label not in mapping], mapping.values(), preserve_canonical=False))
    snapshot['display_labels'] = mapping
    return {label:mapping[label] for label in labels if roles.get(label)=='main'}


def recovery_preview(project, snapshot, roles):
    """Exact local cue count, without constructing or mutating a project."""
    saved = snapshot.get("cue_cache", {})
    counts = {}
    for label, role in roles.items():
        target = ('GAME_BACKGROUND' if role == 'game' or (role == 'unconfirmed' and not anonymous_snapshot(snapshot)) else
                  role[6:] if isinstance(role,str) and role.startswith('merge:') else label)
        if role not in {'main','game','unconfirmed'} and not (target != label and roles.get(target)=='main'):
            continue
        current = [cue for cue in project.cues if cue.speaker_id == label]
        if saved.get(label):
            amount = len(saved[label])
        elif current:
            amount = len(current)
        else:
            amount = 0 if snapshot.get('allow_raw_recovery') is False else sum(min(len(str(row.get("text") or "")), max(1, math.ceil(
                (round(row["end"] * 1000) - round(row["start"] * 1000)) / 5000)))
                for row in snapshot["raw_segments"] if str(row.get("speaker") or "S00") == label
                and str(row.get("text") or "").strip())
        counts[target] = counts.get(target,0)+amount
    return counts


def anonymous_snapshot(snapshot):
    return snapshot.get('source') in {'nemotron','native','filetrans','diarizen'} or snapshot.get('processing',{}).get('mode') in {'nemotron','native','filetrans','diarizen'} or any(
        row.get('speaker_evidence',{}).get('source')=='nemotron' for row in snapshot.get('raw_segments',[]))


def confirmation_message(snapshot):
    """Describe current evidence without treating an anonymous label as a person."""
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    processing = snapshot.get('processing') or {}
    if processing.get('status') == 'failed':
        return '说话人识别未能完成，身份需要确认；请打开说话人管理检查可用候选。'
    rows = snapshot.get('raw_segments') or []
    labels = {str(row.get('speaker') or '').strip() for row in rows if isinstance(row, dict)} - {''}
    if len(labels) > 1:
        return '发现多个说话人标签，需要确认；标签数量不等于真人数量。请打开说话人管理检查候选。'
    if len(labels) == 1:
        return '当前只有一个说话人标签，身份尚未确认；这不能证明全片只有一位说话人。请打开说话人管理检查。'
    return '没有足够的说话人身份信息；请打开说话人管理检查可用候选。'


def candidate_snapshot(rows, retained=(), expected=0, *, source=None):
    raw = copy.deepcopy(list(rows))
    _check_rows(raw)
    statistics = candidate_statistics(raw)
    labels = {item["label"] for item in statistics}
    retained = set(retained) & labels
    counts = {item["label"]: item["utterances"] for item in statistics}
    sustained = {item["label"] for item in statistics if item["sustained"]}
    pending = len(labels)>1 or bool(sustained - retained) or (expected > 0 and len(retained) != expected)
    anonymous = source in {'moss','nemotron','native','filetrans','diarizen'} or any(
        row.get('speaker_evidence',{}).get('source')=='nemotron' for row in raw)
    return {
        "version": 1, "raw_segments": raw, "source": source or 'moss',
        "roles": {label:('unconfirmed' if anonymous else 'main' if counts.get(label,0)>10 else 'game') for label in labels},
        "reasons": {item['label']:'语音样本不足，身份待复核；原文保留可恢复'
                    for item in statistics if len(labels)>1 and item['needs_identity_review']},
        "auto_policy": "background-utterance-v2", "utterance_counts":counts, "main_threshold":10,
        "expected_speakers": int(expected), "needs_confirmation": pending or anonymous,
        "confirmed_by": "", "retained_at_recognition": sorted(retained),
        "timing_owner": "MOSS_DEGRADED", "cue_cache": {},
    }


def detached_snapshot(snapshot):
    """``snapshot`` to change roles in. Raw rows and saved caption rows are shared: they are
    only read, and replaced as a whole. Copying them took most of every click (2026-12-23)."""
    return {key: value if key == "raw_segments" else
            {label: list(rows) for label, rows in value.items()} if key == "cue_cache" else copy.deepcopy(value)
            for key, value in snapshot.items()}


def load_candidate_snapshot(project, cache_directory=None):
    """Read old project evidence through its report; never write source caches."""
    existing = project.generation_metadata.get("speaker_recovery")
    if isinstance(existing, dict) and existing.get("raw_segments"):
        state = detached_snapshot(existing)
        if not state.get('confirmed_by') and state.get('auto_policy')=='fragment-review-v1':
            stats = candidate_statistics(state['raw_segments'])
            for item in stats:
                if len(stats)>1 and item['needs_identity_review']:
                    state['roles'][item['label']]='ignore'
                    state.setdefault('reasons',{})[item['label']]='语音样本不足，身份待复核；原文保留可恢复'
        return state
    report = {}
    if project.report_path and Path(project.report_path).is_file():
        report = json.loads(Path(project.report_path).read_text(encoding="utf-8-sig"))
    directory = cache_directory or report.get("cache", {}).get("directory")
    if not directory:
        raise ValueError("工程未保存原始 MOSS 候选，且任务报告没有缓存路径。请选择本素材的 MOSS 缓存目录。")
    source = Path(directory) / "moss.json"
    blob = source.read_bytes()
    payload = json.loads(blob.decode("utf-8-sig"))
    identity = payload.get("identity", {})
    source_path = os.path.normcase(os.path.abspath(str(identity.get("path") or "")))
    media_path = os.path.normcase(os.path.abspath(project.media.path))
    if source_path != media_path:
        raise ValueError("MOSS 缓存不属于当前媒体，未应用。")
    media = Path(project.media.path)
    if media.is_file():
        stat = media.stat()
        if identity.get("size") != stat.st_size or identity.get("mtime_ns") != stat.st_mtime_ns:
            raise ValueError("媒体已变化，MOSS 缓存身份不匹配，未应用。")
    rows = payload.get("data", {}).get("segments", [])
    if not rows:
        raise ValueError("缓存中没有 MOSS 段。")
    expected = report.get("settings", {}).get("content_profile", {}).get("expected_speakers", 0)
    snapshot = candidate_snapshot(rows, {cue.speaker_id for cue in project.cues}, int(expected or 0))
    snapshot.update(source_path=str(source), source_sha256=hashlib.sha256(blob).hexdigest())
    vad_path=Path(directory)/'firered_vad.json'
    if vad_path.is_file():
        try:
            vad=json.loads(vad_path.read_text(encoding='utf-8-sig'))
            if vad.get('identity')==identity and isinstance(vad.get('data'),list):
                snapshot['vad_intervals']=copy.deepcopy(vad['data'])
        except (OSError,ValueError):
            pass  # VAD is optional evidence, never a reason to reject a manual label.
    return snapshot


def apply_automatic_candidate_policy(project):
    """Only on newly generated projects; archive exact final cues before hiding."""
    state=project.generation_metadata.get('speaker_recovery',{})
    if state.get('confirmed_by') or state.get('auto_policy') != 'fragment-review-v1': return
    saved=state.setdefault('cue_cache',{})
    for label in {cue.speaker_id for cue in project.cues}:
        saved[label]=[asdict(cue) for cue in project.cues if cue.speaker_id==label]
    ignored={key for key,value in state.get('roles',{}).items() if value=='ignore'}
    state['ignored_cue_count']=sum(c.speaker_id in ignored for c in project.cues)
    project.cues=[c for c in project.cues if c.speaker_id not in ignored]
    active={c.speaker_id for c in project.cues}
    project.speakers=[s for s in project.speakers if s.id in active]


def speech_turns(snapshot):
    """What ``representative_row`` reads, sorted once for all labels of a recording."""
    by_label = {}
    for row in snapshot["raw_segments"]:
        by_label.setdefault(str(row.get("speaker") or "S00"), []).append(row)
    turns = sorted(((float(row["start"]), float(row["end"]), row.get("speaker")) for row in snapshot["raw_segments"]),
                   key=lambda turn: turn[:2])
    return by_label, turns, [turn[0] for turn in turns], max((end - start for start, end, _ in turns), default=0.0)


def representative_row(snapshot, label, turns=None):
    by_label, others, starts, longest = turns or speech_turns(snapshot)
    rows = by_label.get(label)
    if not rows:
        raise ValueError("该标签没有原始语音段。")
    # Prefer a long clean turn over a turn overlapped by another label.
    def score(row):
        # Only rows starting within one longest-turn of this row can overlap it;
        # the window keeps long recordings fast with the same exact sum.
        lo = bisect.bisect_right(starts, row["start"] - longest)
        hi = bisect.bisect_left(starts, row["end"])
        overlap = sum(max(0, min(row["end"], end) - max(row["start"], start))
                      for start, end, who in others[max(0, lo - 1):hi] if who != label)
        return (row["end"] - row["start"] - overlap, row["end"] - row["start"])
    return max(rows, key=score)


def representative_interval(snapshot, label):
    row = representative_row(snapshot, label)
    start = max(0, round(row["start"] * 1000) - 150)
    duration = min(4000, max(2000, round((row["end"] - row["start"]) * 1000) + 300))
    return start, start + duration


def rebuild_selected_speakers(project, snapshot, roles):
    """Prepare an atomic update of the current project; edited cues are reused.

    New labels use MOSS's existing natural sentence boundaries, with a local
    proportional split only above five seconds. No speculative text correction.
    Every newly restored cue remains explicitly pending human timing/text review.
    """
    from ..projects.studio_project import StudioCue, StudioSpeaker, SubtitleProject

    state = copy.deepcopy(snapshot)
    # Revalidate persisted evidence too: manual authority cannot recover corrupt data.
    candidate_snapshot(state["raw_segments"])
    labels = {item["label"] for item in candidate_statistics(state["raw_segments"])}
    def merge_target(role):
        return role[6:] if isinstance(role,str) and role.startswith('merge:') else ''
    if set(roles) != labels or any(role not in {"main", "game", "ignore", "unconfirmed"}
            and not (merge_target(role) in labels and roles[merge_target(role)] == 'main') for role in roles.values()):
        raise ValueError("请为全部原始标签选择有效用途。")
    selected = {label for label, role in roles.items() if role == "main"}
    anonymous=anonymous_snapshot(state)
    pending={label for label,role in roles.items() if role=='unconfirmed'} if anonymous else set()
    background = {label for label,role in roles.items() if role=='game' or (role=='unconfirmed' and not anonymous)}
    restored = selected | background | pending | {label for label, role in roles.items() if merge_target(role)}
    if not restored:
        raise ValueError("至少保留一个主要或背景标签。")
    unresolved = [item["label"] for item in candidate_statistics(state["raw_segments"])
                  if roles[item["label"]] == "unconfirmed"]
    # An explicit label selection is final authority, including when an unrelated
    # candidate or the old expected-count hint is still unresolved. Never run the
    # Stage 5 span/count, host_priority, FireRed or confidence gates on this path.
    result = SubtitleProject.from_dict(project.to_dict())
    saved = state.setdefault("cue_cache", {})
    current_cues = {cue.id:cue for cue in project.cues}
    known_ids = {row['id'] for rows in saved.values() for row in rows}
    for label, rows in saved.items():
        saved[label] = [dict(asdict(current_cues[row['id']]),speaker_id=label)
                        if row['id'] in current_cues else row for row in rows]
    for cue in project.cues:
        if cue.id not in known_ids:
            saved.setdefault(cue.speaker_id,[]).append(asdict(cue))
    cues = []
    current = {speaker.id: speaker for speaker in project.speakers}
    added = []
    used_ids = {cue.id for cue in project.cues}
    for label in sorted(restored):
        if saved.get(label):
            cues.extend(StudioCue(**copy.deepcopy(row)) for row in saved[label])
            continue
        added.append(label)
        if state.get('allow_raw_recovery') is False:
            raise ValueError(f'{label} 没有最终字幕缓存；未从 MOSS 原文覆盖 API 文字。')
        cues.extend(_raw_cues(result, state, label, used_ids))
        saved[label] = [asdict(cue) for cue in cues if cue.speaker_id == label]
    for cue in cues:
        cue.speaker_id = merge_target(roles.get(cue.speaker_id,'')) or cue.speaker_id
    missing = selected - {cue.speaker_id for cue in cues}
    if missing:
        raise ValueError("已选标签没有可恢复的有效原文：" + "、".join(sorted(missing)))
    result.cues = sorted({cue.id:cue for cue in cues}.values(), key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
    result.speakers = [copy.deepcopy(current.get(label)) or StudioSpeaker(label, name=label, style_id=result.styles[0].id)
                       for label in sorted(selected|background|pending)]
    for speaker in result.speakers:
        speaker.hidden = False
        speaker.is_host = speaker.id in selected if anonymous else speaker.is_host or speaker.id in selected
    from ..projects.speaker_names import ensure_speaker_names
    mapping = ensure_speaker_names(result)
    for cue in result.cues:
        for ref in cue.evidence_refs:
            if isinstance(result.asr_evidence.get(ref), dict):
                result.asr_evidence[ref].setdefault("raw_moss_label", cue.speaker_id)
    state.update(roles=dict(roles), needs_confirmation=bool(pending), confirmed_by="user",
                 unconfirmed_candidates=unresolved, display_labels=mapping,
                 newly_restored=added,
                 ignored_cue_count=sum(len(rows) for label,rows in saved.items() if roles.get(label)=='ignore'),
                 merged_cue_count=sum(len(rows) for label,rows in saved.items() if merge_target(roles.get(label,''))),
                 reconstruction="exact cached cues; missing legacy MOSS cues use natural boundaries; no model requests")
    result.generation_metadata["speaker_recovery"] = state
    result.studio_state["speaker_track_order"] = list(mapping)
    if background:
        from ..projects.speaker_organization import organize
        result=organize(result,background,'background')
    # Identity-only decisions never alter authored text, segmentation or timing.
    result.validate()
    return result


def _raw_cues(result, state, label, used_ids):
    """Cues for a label without cached captions, on MOSS's natural boundaries."""
    from ..projects.studio_project import StudioCue

    cues = []
    for index, row in enumerate(state["raw_segments"]):
        if str(row.get("speaker") or "S00") != label or not str(row.get("text") or "").strip():
            continue
        text = str(row["text"])
        start, end = round(row["start"] * 1000), round(row["end"] * 1000)
        parts = min(len(text), max(1, math.ceil((end-start)/5000)))
        for part in range(parts):
            lo, hi = len(text)*part//parts, len(text)*(part+1)//parts
            cue_id = f"moss-{label}-{index}-{part}"
            while cue_id in used_ids:
                cue_id += "-r"
            used_ids.add(cue_id)
            a, b = start+(end-start)*lo//len(text), start+(end-start)*hi//len(text)
            ref = f"moss-raw:{index}:{part}"
            result.asr_evidence[ref] = {
                "speaker_id": label, "raw_moss_label": label, "text": text[lo:hi], "moss_text": text,
                "start_ms": a, "end_ms": b, "moss_start": row["start"], "moss_end": row["end"],
                "acoustic_start_ms": start, "acoustic_end_ms": end,
                "display_split_estimated": parts > 1,
                "confidence": 0.5, "final_timing_owner": "MOSS_DEGRADED",
                "review_required": True, "source": "user-selected MOSS cache",
            }
            cues.append(StudioCue(cue_id, a, b, text[lo:hi], speaker_id=label,
                                  evidence_refs=[ref], style_id=result.styles[0].id))
    return cues


def candidate_destination(roles, label, anonymous, _seen=frozenset()):
    """Track that holds a label's captions under its role; None when ignored."""
    role = str(roles.get(label, "unconfirmed"))
    if role == "ignore":
        return None
    if role == "game" or (role == "unconfirmed" and not anonymous):
        return "GAME_BACKGROUND"
    if role.startswith("merge:"):
        target = role[6:]
        if target in _seen or target == label or target not in roles:
            return None
        return candidate_destination(roles, target, anonymous, _seen | {label})
    return label


def _check_rows(rows):
    """Persisted evidence is checked again: a manual choice cannot recover corrupt data."""
    for row in rows:
        start, end = float(row["start"]), float(row["end"])
        if not math.isfinite(start + end) or start < 0 or end <= start:
            raise ValueError("MOSS 候选时间区间无效")


def ignored_track(roles, label):
    """The ignored label whose track a label's captions were on; None while they are on the timeline."""
    passed = set()
    while label in roles and label not in passed:
        passed.add(label)
        role = str(roles[label])
        if role == "ignore":
            return label
        label = role[6:] if role.startswith("merge:") else None
    return None


def apply_candidate_role(project, snapshot, label, role, *, decision_source='manual'):
    """One label's new role; see ``apply_candidate_roles``. None when it is unchanged."""
    return apply_candidate_roles(project, snapshot, [(label, role)], decision_source=decision_source)


def apply_candidate_roles(project, snapshot, changes, *, decision_source='manual'):
    """Several labels' roles applied in order as one result (one undo step).

    Unlike ``rebuild_selected_speakers`` nothing else is rebuilt from the
    cache: other labels, manual reassignments and deletions stay as they are.
    The captions that still follow a label's previous role (its own track,
    or its cached cues, and what was cut from them since, on the track its
    role sent them to) move to the new track. Ignoring keeps exactly the
    captions that were on the track in ``cue_cache``; choosing another role
    brings those back, through whatever was cut from the film in the meantime
    (``timeline.set_aside_captions``). Every label keeps its own role record,
    so a merged label can be split again. Unchanged roles are skipped; returns
    ``None`` when nothing changes. No model is requested.

    2026-12-23: the evidence is read, the captions copied and the result checked
    once for the whole action. All of it was repeated for every label, each time with
    a copy of every caption and of all the evidence: ignoring 133 small speakers of
    2,489 captions held the window for a minute."""
    from ..projects.speaker_names import ensure_speaker_names
    from ..projects.studio_project import StudioCue, StudioSpeaker
    from ..timeline import set_aside_captions

    background = "GAME_BACKGROUND"
    state = detached_snapshot(snapshot)
    _check_rows(state["raw_segments"])
    labels = candidate_labels(state["raw_segments"])
    known = set(labels)
    roles = {item: str(state.get("roles", {}).get(item, "unconfirmed")) for item in labels}
    anonymous = anonymous_snapshot(state) or decision_source == "low_share_restore"
    saved = state.setdefault("cue_cache", {})
    films = state[set_aside_captions.FILM] = dict(state.get(set_aside_captions.FILM) or {})
    from ..projects.single_speaker import give_back_confirmed_captions
    result = None
    was = dict(state.get("roles") or {})    # as the last finished step left it, with labels the evidence does not have

    for label, role in changes:
        if label not in known:
            raise ValueError("未知的说话人标签。")
        role = str(role)
        target = role[6:] if role.startswith("merge:") else ""
        if role not in {"main", "game", "ignore", "unconfirmed"} and not target:
            raise ValueError("请选择有效用途。")
        if role == "unconfirmed" and not anonymous:
            raise ValueError("这个来源没有“待确认”轨道，请选择主要、游戏声或忽略。")
        if target and (target == label or target not in roles
                       or candidate_destination(roles, target, anonymous) != target):
            raise ValueError("只能并入仍有自己字幕轨的说话人。")
        if roles[label] == role:
            continue
        previous_role = roles[label]
        old_destination = candidate_destination(roles, label, anonymous)
        # Ignored with the track it was on: that track's rows are the current ones.
        track = ignored_track(roles, label) or label
        was.update(roles)

        first = result is None
        if first:
            # A role edit owns speaker assignments, not media or alignment evidence.
            # Do not serialize the live document from inside a button's input slot.
            result = copy.copy(project)
            result.cues = [copy.copy(cue) for cue in project.cues]
            result.speakers = copy.deepcopy(project.speakers)
            result.generation_metadata = dict(project.generation_metadata)
            for key in ("speaker_organization", "speaker_names"):
                if key in result.generation_metadata:
                    result.generation_metadata[key] = copy.deepcopy(result.generation_metadata[key])
            result.studio_state = dict(project.studio_state)
            organization = result.generation_metadata.setdefault("speaker_organization", {})
            identities = organization.setdefault("original_speakers", {})
            display = state.setdefault("display_labels", {})
        holder = set_aside_captions.holders(result, dict(was))
        give_back_confirmed_captions(result, state, label, previous_role, old_destination)
        away = track not in {speaker.id for speaker in result.speakers}
        roles[label] = role
        new_destination = candidate_destination(roles, label, anonymous)

        cached = {row["id"]: row for row in saved.get(label, []) if isinstance(row, dict) and row.get("id")}
        # Halves of these captions that already had another speaker when the label joined a track.
        parted = state.get("parted_captions", {}).get(label, ())
        following = [cue for cue in result.cues if cue.speaker_id == label or (
            old_destination is not None and cue.speaker_id == old_destination
            and set_aside_captions.belongs(cue.id, cached, parted))]
        moving = {cue.id for cue in following}
        left_out = set_aside_captions.claim(result, label, old_destination or track, holder, was, cached, parted,
                                            new_destination)
        for cue in following:
            cached[cue.id] = dict(asdict(cue), speaker_id=label)
        arrived, seen = False, None
        if old_destination is not None:
            if new_destination is None:
                set_aside_captions.file_translations(result, following)
                saved[label] = [cached[cue.id] for cue in following]
                films.pop(label, None)
                if moving:
                    result.cues = [cue for cue in result.cues if cue.id not in moving]
        else:
            rows = [row for row in saved.get(track, []) if isinstance(row, dict) and row.get("id")]
            film = films.get(track)
            if track != label:
                own = {row["id"] for row in rows if set_aside_captions.belongs(row["id"], cached, parted)}
                saved[track] = [row for row in rows if row["id"] not in own]
                rows = [row for row in rows if row["id"] in own]
            films.pop(label, None)
            seen = set_aside_captions.seen(result, track)
            if new_destination is None:
                saved[label] = [dict(row, speaker_id=label) for row in rows]
                if film is not None:
                    films[label] = film
            else:
                present = {cue.id for cue in result.cues}
                restored = [StudioCue(**copy.deepcopy(row)) for row in rows if row["id"] not in present]
                if not restored and not cached and not left_out and state.get("allow_raw_recovery") is not False:
                    # Legacy MOSS labels never had captions: use the raw sentences,
                    # marked for review. API text is never replaced by MOSS text.
                    restored = _raw_cues(result, state, label, set(present))
                    state["newly_restored"] = sorted(set(state.get("newly_restored", [])) | {label})
                restored, back = set_aside_captions.come_back(
                    result, restored, seen, label=label, track=track, mine=left_out if away else (), film=film)
                left_out = back if away else left_out
                cached = {key: row for key, row in cached.items() if key in present}
                cached.update((cue.id, dict(asdict(cue), speaker_id=label)) for cue in restored)
                moving.update(cue.id for cue in restored)
                following.extend(restored)
                result.cues.extend(restored)
                arrived = bool(restored)
        if new_destination is not None:
            for cue in following:
                cue.speaker_id = new_destination
            for entry in left_out:          # back on the timeline, they are known by their id alone
                cached.setdefault(entry["cue"]["id"], dict(entry["cue"], speaker_id=label))
            saved[label] = list(cached.values())
        elsewhere = []
        if cached and new_destination not in (None, label):
            elsewhere = [cue.id for cue in result.cues
                         if cue.id not in moving and set_aside_captions.belongs(cue.id, cached)]
            elsewhere += [cue_id for entry in set_aside_captions.left_out(result)
                          if not any(entry is own for own in left_out)
                          and set_aside_captions.belongs(cue_id := entry["cue"]["id"], cached)]
        if elsewhere or parted:
            state["parted_captions"] = {**state.get("parted_captions", {}), label: elsewhere}
            if not elsewhere:
                del state["parted_captions"][label]
        if first or arrived:
            result.cues.sort(key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))

        if moving or left_out:              # these follow the role now, not an earlier merge on the board
            organization.get("current_speaker_ids", {}).pop(label, None)
        names = result.generation_metadata.get("speaker_names", {}).get("entries", {})
        current = {speaker.id: speaker for speaker in result.speakers}
        if label in current and new_destination != label:
            identities[label] = asdict(current[label])
            display[label] = current[label].name or label
            result.speakers = [speaker for speaker in result.speakers if speaker.id != label]
        if (old_destination == background and new_destination != background
                and not any(cue.speaker_id == background for cue in result.cues)
                and background not in map(set_aside_captions.holders(result, {**was, **roles}),
                                          {entry["cue"]["speaker_id"] for entry in set_aside_captions.left_out(result)})):
            result.speakers = [speaker for speaker in result.speakers if speaker.id != background]
        added = new_destination is not None and new_destination not in {speaker.id for speaker in result.speakers}
        if added:
            identity = identities.get(new_destination)
            if isinstance(identity, dict) and identity.get("id") == new_destination:
                speaker = StudioSpeaker(**{key: identity[key] for key in
                                           ("id", "name", "style_id", "color", "hidden", "is_host",
                                            "name_color", "name_font", "name_bold") if key in identity})
            elif new_destination == background:
                speaker = StudioSpeaker(background, name="游戏背景声")
            else:
                name = (names.get(new_destination, {}).get("name") if isinstance(names.get(new_destination), dict) else "")
                speaker = StudioSpeaker(new_destination, name=name or display.get(new_destination) or new_destination,
                                        style_id=result.styles[0].id)
            speaker.hidden = False
            result.speakers.append(speaker)
            organization.get("current_speaker_ids", {}).pop(new_destination, None)
        for speaker in result.speakers:
            if speaker.id == label:
                speaker.is_host = role == "main" or (speaker.is_host and not anonymous)
        ids = [speaker.id for speaker in result.speakers]
        present_ids = set(ids)
        order = [item for item in result.studio_state.get("speaker_track_order", []) if item in present_ids]
        ordered = set(order)
        result.studio_state["speaker_track_order"] = order + [item for item in ids if item not in ordered]
        if first or added:                  # a speaker who only leaves gives nobody a new name
            display.update(ensure_speaker_names(result))
        state.update(roles=roles)
        result.generation_metadata["speaker_recovery"] = state
        state.setdefault('role_decisions', {})[label] = decision_source
        if decision_source == 'manual':
            state.setdefault('reasons', {})[label] = '用户手动选择；不会再按低占比自动忽略。'
        set_aside_captions.settle(result.studio_state, set_aside_captions.waiting(result), label, seen)

    if result is None:
        return None
    if not films:
        state.pop(set_aside_captions.FILM, None)
    active_labels = {cue.speaker_id for cue in result.cues}
    pending = [item for item in labels if roles[item] == "unconfirmed" and item in active_labels] if anonymous else []
    state.update(roles=roles, needs_confirmation=bool(pending), confirmed_by="system_low_share" if decision_source == 'low_share' else "user",
                 unconfirmed_candidates=pending)
    state['ignored_cue_count'] = set_aside_captions.ignored_count(result)
    speaker_ids = {speaker.id for speaker in result.speakers}
    if len({cue.id for cue in result.cues}) != len(result.cues):
        raise ValueError("恢复的字幕身份重复。")
    if any(cue.speaker_id not in speaker_ids or cue.end_ms <= cue.start_ms for cue in result.cues):
        raise ValueError("说话人用途产生了无效的字幕引用或时间。")
    return result
