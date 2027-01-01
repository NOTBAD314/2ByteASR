"""Remarks about a sentence as a whole on the proofread page (2026-12-22): it belongs to the next one, it holds
several, it was never said.

A row keeps them in ``row["moves"]``: ``id, kind (join / cut / drop), text`` (the sentence it was made for), ``next``
(join), ``at`` (cut: places in ``text``), ``why, ai, reviewed``. Local rules only name what cannot be right; the AI is
asked along with 「AI 校对」. Nothing here changes a caption before its ✓ is pressed, and 「全部改好」 leaves them alone.
AI remarks and answered ones are kept in the review's record of the caption, the local ones are found again.
"""
from __future__ import annotations

import json
import re

from ..i18n import tr
from . import proofread_structure as structure
from .proofread_retention import row_record
from ..providers import ai_journal

FIELDS = ("id", "kind", "text", "next", "at", "why", "ai", "reviewed")
CLOSE_MS, AI_JOIN_MS, LONGEST_JOINED = 150, 1000, 42
BATCH, AROUND = 160, 6
MAX_CONTEXT_SPLITS = 3
# A caption that is nothing but one of these is the end of the one before it.
TAILS = frozenset("的 了 吧 呢 吗 嘛 地 着 过 们 的话 了吧 了呢 了吗 了啊 的吧 的呢 的吗 的啊".split())
# What recognizers write over silence and music.
NEVER_SAID = re.compile(r"请不吝点赞|明镜与点点|amara\.org|字幕(?:由|志愿者|製作|制作)|由 ?amara|"
                        r"thank(?:s| you) for watching|ご視聴ありがとうございました", re.I)
_SOUNDS = re.compile(r"[^\W_]", re.U)


def _letters(text):
    return "".join(_SOUNDS.findall(text)).casefold()


def _weight(text):
    """Its length in Chinese characters; two Latin letters count for one."""
    return sum(.5 if ord(char) < 0x2E80 else 1 for char in text)


def _move(kind, text, why, *, ai=False, next="", at=()):
    place = "-".join(map(str, at))
    return dict(id=":".join(part for part in (kind, next, place) if part), kind=kind, text=text, next=next, at=tuple(at),
                why=why, ai=ai, reviewed=False)


def sentences(page):
    """The captions a remark can be made about (no translation, none that is locked), in the order of time, and
    {caption: the next one, when the same speaker goes on and nothing lies between them}."""
    project, _studio = page._live_project()
    if project is None:
        return [], {}
    from ..projects.document_read import read_records_only
    cues = {cue.id: cue for cue in read_records_only(project)}
    rows = [row for row in page._rows if row["target"].layer == "original" and row["target"].storage == "cue"
            and row["cue_id"] in cues]
    locked = structure._locked(page, project, [cues[row["cue_id"]] for row in rows])
    after = {row["cue_id"]: other for row, other in zip(rows, rows[1:])
             if row["speaker_id"] == other["speaker_id"] and not {row["cue_id"], other["cue_id"]} & locked
             and row["start_ms"] < row["end_ms"] <= other["start_ms"] < other["end_ms"]}
    return [row for row in rows if row["cue_id"] not in locked], after


# ---- what cannot be right -----------------------------------------------------------
def look_over(page):
    """The local remarks. Answers given before and what the AI said stay."""
    rows, after = sentences(page)
    for row in rows:
        text, found = row["base"], []
        other = after.get(row["cue_id"])
        gap = other["start_ms"] - row["end_ms"] if other is not None else 0
        if NEVER_SAID.search(text):
            found.append(_move("drop", text, tr("识别常在没人说话的地方写出这样的句子")))
        if other is not None and gap <= CLOSE_MS and other["base"].strip("，。！？,.!? ") in TAILS \
                and _weight(text + other["base"]) <= LONGEST_JOINED:
            found.append(_move("join", text, tr("后面只剩「{text}」，中间没有停顿", text=other["base"]), next=other["cue_id"]))
        words = _letters(text)
        if other is not None and len(words) >= 4 and words == _letters(other["base"]) and gap <= CLOSE_MS \
                and other["end_ms"] - other["start_ms"] < 55 * len(words):
            twice = _move("drop", other["base"], tr("和上一句一样，而且时间短得说不完"))
            _put(other, [twice])
        _put(row, found)


def _put(row, found):
    known = {move["id"]: move for move in row.get("moves") or ()}
    for move in found:
        if move["id"] not in known:
            known[move["id"]] = move
    if known:
        row["moves"] = list(known.values())


def settle(page, row):
    """After an edit: remarks that no longer fit go, the places of a cut move with the words."""
    kept, text = [], row["base"]
    for move in row["moves"]:
        if move["kind"] == "join":
            index = page._row_indexes.get(move["next"])
            other = page._rows[index] if index is not None else None
            here = page._row_indexes.get(row["cue_id"], -1)
            between = page._rows[here + 1:index] if index is not None and index > here else (None,)
            if other is None or other["speaker_id"] != row["speaker_id"] or any(
                    one is None or one.get("group_first", True) for one in between):
                continue
        elif move["text"] != text:
            if move["kind"] == "drop":
                continue
            places = {structure._mapped(move["text"], text, place) for place in move["at"]}
            move["at"] = tuple(sorted(place for place in places if 0 < place < len(text)))
            if not move["at"]:
                continue
        move["text"] = text
        kept.append(move)
    row["moves"] = kept


# ---- kept with the project ------------------------------------------------------------
def record_of(row):
    """What the review's record of the caption keeps: what was paid for, and the answers."""
    return [{key: list(move[key]) if key == "at" else move[key] for key in FIELDS}
            for move in row.get("moves") or () if move["ai"] or move["reviewed"]]


def restored(saved):
    moves = []
    for move in saved if isinstance(saved, (list, tuple)) else ():
        if isinstance(move, dict) and set(FIELDS) <= move.keys() and move["kind"] in {"join", "cut", "drop"}:
            moves.append({**{key: move[key] for key in FIELDS}, "at": tuple(move["at"])})
    return moves


# ---- ✓ and ✕ ----------------------------------------------------------------------------
def answer(page, cue_id, move_id, taken):
    def pending():
        row = page._by_id.get(cue_id)
        move = next((item for item in (row or {}).get("moves") or () if item["id"] == move_id), None)
        if move is None or move["reviewed"] or move["text"] != row["base"]:
            return None, None
        return row, move

    row, move = pending()
    if move is None:
        return
    # Committing can rewrite moves in place, drop a sentence or replace the
    # suggestion with another bearing the same id (notably "drop").
    expected = dict(move)
    neighbour = page._by_id.get(move["next"], {}).get("base")
    page.list.commit_pending_edit()
    row, move = pending()
    if move != expected or page._by_id.get(expected["next"], {}).get("base") != neighbour:
        return
    page._hold_row(cue_id)
    if not taken:
        _leave(page, row, move)
    elif move["kind"] == "join":
        page._join([cue_id, move["next"]])
    elif move["kind"] == "drop":
        page._delete_keys([cue_id])
    elif not _cut_all(page, cue_id, move["at"]):
        return
    if not page._is_cue_pending(page.list.current):
        page._jump_next_pending(False)


def _cut_all(page, cue_id, places):
    """Every place of the remark at once, one undo step; from the last to the first, the left half keeps its name."""
    stack = None

    def begin_once(undo_stack):
        # Even an empty macro discards redo. Only open one when cut() has
        # validated a split and constructed the command it is about to push.
        nonlocal stack
        if stack is None:
            stack = undo_stack
            stack.beginMacro(tr("切开字幕"))

    made = 0
    places = sorted({p for p in places if type(p) is int}, reverse=True)
    try:
        for place in places:
            made += bool(structure.cut(page, cue_id, place, before_push=begin_once if len(places) > 1 else None))
    finally:
        if stack is not None:
            stack.endMacro()
    if made > 1:
        page._set_status(tr("切成 {count} 句", count=made + 1))
    return made


def _leave(page, row, move):
    """Not wanted: it is not brought up again; Ctrl+Z brings it back."""
    project, host, _changed = structure._host(page)
    if project is None:
        return
    before = row_record(row)
    move["reviewed"] = True
    after = row_record(row)
    command = structure._ReviewFollows(project, {row["cue_id"]: after}, {row["cue_id"]: before}, tr("不采用建议"))
    page._writing = True
    try:
        host.session.undo_stack.push(command)
    finally:
        page._writing = False
    page._persist_soon(*page._live_project())
    page._apply_filter(cue_ids={row["cue_id"]})
    page._set_status(tr("这句保持原样，不再提这条建议"))


# ---- the AI ---------------------------------------------------------------------------------
SYSTEM = """你在检查一份字幕的分句，只看哪里断错了，不改字。每行一句：编号|说话人|和上一句隔几秒|文字。
只找三种问题，拿不准就不提：
join：这一行和紧接着的下一行，是同一个人说的同一句话被从中间断开，单看哪一半都不完整。
cut：一行里连着两句以上各自完整的话，读起来太长。at 列出每个断点前面紧挨着的 3 到 8 个字，逐字照抄原文。
drop：这一行不是片子里的人说的，是识别凭空写出来的，例如求订阅的套话、字幕组署名、无故重复上一行的整句。
真的说出口的口头禅、笑声、语气词、重复强调都要留着。换了说话人、停顿以后才说的，不要 join。
只返回 JSON：{"moves":[{"kind":"join","line":12,"why":"…"},{"kind":"cut","line":15,"at":["…"],"why":"…"},{"kind":"drop","line":20,"why":"…"}]}。
why 用%s写，不超过 15 个字。没有问题就返回 {"moves":[]}。"""
SCHEMA = {"type": "object", "required": ["moves"], "properties": {"moves": {"type": "array", "items": {
    "type": "object", "required": ["kind", "line", "why"], "properties": {
        "kind": {"type": "string", "enum": ["join", "cut", "drop"]}, "line": {"type": "integer"},
        "at": {"type": "array", "items": {"type": "string"}}, "why": {"type": "string"}}}}}}


def request_lines(page, wanted):
    """What a review thread needs: [(caption, speaker, start, end, words)] of the captions in ``wanted``."""
    wanted = set(wanted)
    return [(row["cue_id"], row["speaker_id"] or "", row["start_ms"], row["end_ms"], row["base"]) for row in sentences(page)[0]
            if row["cue_id"] in wanted and row["base"].strip()]


class SentenceFailures(list):
    """List-compatible diagnostics and the exact outcome of each requested sentence."""
    def __init__(self):
        super().__init__()
        self.completed = set()
        self.retryable = set()
        self.uncertain = set()


def _owned_moves(reply, lines, targets, part):
    """An empty list is a valid 'keep'. A damaged row is not a 'keep' for its owner."""
    from ..providers.response_json import reasoning_markup
    rows = reply.get('moves') if isinstance(reply, dict) else None
    if not isinstance(rows, list):
        raise ValueError('Expected a list of proofreading suggestions')
    seen, damaged, valid = set(), set(), []
    unowned = False
    for row in rows:
        line = row.get('line') if isinstance(row, dict) else None
        if type(line) is not int or line - 1 not in part:
            unowned = True
            continue
        i = line - 1
        if i not in targets:
            continue  # context from a neighbouring batch
        why, kind = row.get('why'), row.get('kind')
        if (i in seen or not isinstance(why, str) or not why.strip() or reasoning_markup(why)
                or kind not in ('join', 'drop', 'cut')
                or (kind == 'cut' and (not isinstance(row.get('at'), list) or not row['at']
                                       or not all(isinstance(w, str) and w.strip() for w in row['at'])))):
            damaged.add(i)
        else:
            valid.append(row)
        seen.add(i)
    if unowned:
        damaged.update(set(targets) - seen)
    # A context line can complete a join, never supply a suggestion of its
    # own. An invalid join or ambiguous anchor must not clear a previous one.
    suggestions = read_reply([row for row in valid if row['line'] - 1 not in damaged], lines, part)
    resolved = {key for key, _ in suggestions}
    damaged.update(i for i in seen if lines[i][0] not in resolved)
    return suggestions, {lines[i][0] for i in damaged}


def _local_context_retry(snapshot):
    """Only a pinned, keyless local caption service can receive smaller requests."""
    from ..providers.ai_providers import _local_caption_schema
    from ..providers.local_caption_retry import local_caption_endpoint
    return local_caption_endpoint(snapshot) and bool(
        _local_caption_schema(snapshot.endpoint(), 'studio_proofread_sentences', SCHEMA))


def ask(lines, settings, token, *, project_id='', project_path='', on_start=None, on_batch=None):
    """{caption: [remarks]} from the model that corrects. A part that fails leaves its captions without remarks."""
    from ..i18n import LANGUAGE_NATIVE_NAMES, current_language
    from ..providers.ai_providers import provider_for_stage
    from ..providers.provider_service import AIClient
    from ..providers.subtitle_request_policy import provider_policy
    from ..providers.asr_provider_snapshot import TimeoutPolicy, resolve_provider_snapshot, snapshot_in_settings
    # Use the same explicit role as the parallel word review. A subsequent
    # edit to group may have changed the shared service profile.
    if settings.get("models") and snapshot_in_settings(settings) is None:
        settings = resolve_provider_snapshot(settings, stage="polish").execution_settings()
    from .studio_glossary_service import review_answer_owner
    snapshot = snapshot_in_settings(settings)
    # A frozen timeout tells the broker that this caller owns the attempt
    # budget. Do not enable a separate readiness POST or a strict-tool probe.
    limits = snapshot.timeout_policy if snapshot is not None else TimeoutPolicy(total=90, read_idle=90)
    owner = review_answer_owner(project_id, project_path, snapshot)
    provider = provider_for_stage(settings, "polish")
    # Direct adapters do not consume the broker's private scheduling fields.
    broker_options = {'_timeout_policy': limits} if isinstance(provider, AIClient) else {}
    policy = provider_policy(provider)
    system = SYSTEM % LANGUAGE_NATIVE_NAMES.get(current_language(), "简体中文")
    speakers = {speaker: f"说话人{number}" for number, speaker in enumerate(dict.fromkeys(line[1] for line in lines), 1)}
    all_found, report = {}, SentenceFailures()
    from collections import deque
    from ..providers.account_refusal import http_status, refuses_whole_task
    todo = deque((range(start, min(len(lines), start + BATCH)), 0) for start in range(0, len(lines), BATCH))
    while todo:
        token.raise_if_cancelled()
        found, failures = {}, SentenceFailures()
        targets, depth = todo.popleft()
        owners = {lines[i][0] for i in targets}
        part = targets if depth else range(max(0, targets.start - AROUND), min(len(lines), targets.stop + AROUND))
        instruction = system
        if part != targets and _local_context_retry(snapshot):
            instruction += f"\n只检查编号 {targets.start + 1} 到 {targets.stop}，其他行只供参考，不要返回。"
        asked = []
        for number in part:
            _cue, speaker, begin, _end, words = lines[number]
            pause = max(0, begin - lines[number - 1][3]) / 1000 if number else 0
            asked.append(f"{number + 1}|{speakers[speaker]}|{pause:.1f}|{' '.join(words.split())}")
        try:
            with ai_journal.asking('proofread_moves', project_id=owner):
                if on_start is not None:
                    on_start(targets.stop)
                token.raise_if_cancelled()
                raw = provider.complete([{"role": "system", "content": instruction}, {"role": "user", "content": "\n".join(asked)}],
                                        max_tokens=policy["max_output_tokens"], temperature=.1,
                                        timeout=(limits.connect, limits.read_idle), **broker_options,
                                        enable_thinking=policy["enable_thinking"], thinking_protocol=policy["thinking_protocol"],
                                        response_format={"type": "json_object"}, stage="studio_proofread_sentences",
                                        structured_retry_system_prompt=None, json_schema=SCHEMA,
                                        cancel_check=token.raise_if_cancelled)
                token.raise_if_cancelled()
                from ..providers.response_json import subtitle_object
                reply = subtitle_object(raw) if isinstance(raw, str) else raw
                suggestions, damaged = _owned_moves(reply, lines, targets, part)
                if damaged == owners:
                    raise ValueError('整句建议的编号或内容不明确')
        except Exception as error:  # noqa: BLE001 - the corrections stand without these remarks
            token.raise_if_cancelled()
            category = ai_journal._said(error)
            if (category == 'request_too_large' and depth < MAX_CONTEXT_SPLITS and len(part) > 1
                    and _local_context_retry(snapshot)):
                # Keep global line IDs. A singleton can only shed outer context;
                # a child with no context must lose at least one whole sentence.
                middle = len(targets) // 2
                todo.appendleft((targets[middle:], depth + 1))
                if middle:
                    todo.appendleft((targets[:middle], depth + 1))
                continue
            status = http_status(error)
            if (ai_journal._unsure(category) or category in
                    ('request_in_progress', 'submission_uncertain', 'server_error', 'transient', 'connection')
                    or (isinstance(status, int) and status >= 500)):
                failures.uncertain.update(owners)
            else:
                failures.retryable.update(owners)
            if category != 'request_too_large' and (refuses_whole_task(error) or category in {
                    'quota_exhausted', 'auth_error', 'authentication_required', 'permission_denied'}):
                failures.retryable.update(lines[i][0] for batch, _ in todo for i in batch)
                todo.clear()
            failures.append(str(error))
        else:
            if damaged:
                failures.append('部分整句建议的编号或内容不明确')
                failures.retryable.update(damaged)
            failures.completed.update(owners - damaged)
            for cue_id, move in suggestions:
                found.setdefault(cue_id, []).append(move)
        all_found.update(found)
        # Keep individual request errors in the legacy message list. The
        # exact unresolved subset is retained separately for every batch.
        if not failures.completed or not report:
            report.extend(failures)
        report.completed.update(failures.completed)
        report.retryable.update(failures.retryable)
        report.uncertain.update(failures.uncertain)
        if on_batch is not None:
            on_batch(found, failures)
    token.raise_if_cancelled()
    return all_found, report


def read_reply(moves, lines, part):
    """The remarks of a reply that fit the captions they name; anything else in it is left out."""
    taken, out = set(), []
    for move in moves if isinstance(moves, list) else ():
        if not isinstance(move, dict) or type(move.get("line")) is not int or move["line"] - 1 not in part:
            continue
        number, kind, why = move["line"] - 1, move.get("kind"), str(move.get("why") or "").strip()[:60]
        cue_id, speaker, start, end, text = lines[number]
        if number in taken or not why:
            continue
        if kind == "join":
            if number + 1 >= len(lines) or number + 1 not in part:
                continue
            other = lines[number + 1]
            if (other[0] == cue_id or other[1] != speaker or not start < end <= other[2] < other[3]
                    or other[2] - end > AI_JOIN_MS or _weight(text + other[4]) > LONGEST_JOINED):
                continue
            made = _move("join", text, why, ai=True, next=other[0])
        elif kind == "cut":
            places = _places(text, move.get("at"))
            if not places:
                continue
            made = _move("cut", text, why, ai=True, at=places)
        elif kind == "drop":
            made = _move("drop", text, why, ai=True)
        else:
            continue
        taken.add(number)
        out.append((cue_id, made))
    return out


def _places(text, said):
    """Where to cut: right after each quoted run of words, with at least two characters on both sides."""
    places, locations, start = [], [], 0
    for words in said if isinstance(said, list) else ():
        words = words.strip() if isinstance(words, str) else ''
        at = text.find(words, start) if words else -1
        if at < 0:
            return []
        locations.append((words, at))
        place = at + len(words)
        while place < len(text) and text[place] in "，。！？、；,.!?; ":
            place += 1
        if len(_letters(text[start:place])) < 2:
            return []
        places.append(place)
        start = place
    if len(_letters(text[start:])) < 2:
        return []
    # The earliest and latest ordered matches must identify the same cuts.
    # This catches overlapping repetitions too, without banning a sequence
    # of repeated words whose full set of anchors has only one placement.
    right = len(text)
    for words, at in reversed(locations):
        if text.rfind(words, 0, right) != at:
            return []
        right = at
    return places


def show(page, found, texts, asked, *, versions=None, inputs=()):
    """The AI's remarks came in, in place of the ones it made before about the captions ``asked``; a caption changed
    meanwhile gets none. Returns how many are shown."""
    rows, after = sentences(page)
    if not rows:
        return 0
    # Undo can restore identical text without restoring the reviewed edit.
    # A join also depends on the version and timing of the following caption.
    sent = {key: (speaker, start, end, text) for key, speaker, start, end, text in inputs}
    current_cues = {cue.id: cue for cue in page._live_project()[0].cues} if inputs and rows else {}
    current = set()
    for row in rows:
        key = row["cue_id"]
        if versions is not None and versions.get(key, 0) != page._cue_versions.get(key, 0):
            continue
        if inputs and sent.get(key) != (row["speaker_id"] or "", row["start_ms"], row["end_ms"], row["base"]):
            continue
        if inputs:
            cue = current_cues.get(key)
            if (cue is None or not cue.text.strip() or cue.text != sent[key][-1]
                    or (cue.speaker_id or "", cue.start_ms, cue.end_ms) != sent[key][:3]):
                continue
        if row["base"] == texts.get(key):
            current.add(key)
    joins = {key: move["next"] for key, items in found.items() for move in items if move["kind"] == "join"}
    if joins:
        # The page may not yet include a caption inserted in Studio. Require
        # adjacency in both views before retiring an older recommendation.
        ordered = sorted(page._live_project()[0].cues, key=lambda c: (c.start_ms, c.end_ms, c.id))
        adjacent = {left.id: right.id for left, right in zip(ordered, ordered[1:]) if left.id in joins}
        stale = {key for key, other in joins.items()
                 if other not in current or adjacent.get(key) != other or after.get(key, {}).get("cue_id") != other}
        current.difference_update(stale)
    count, touched = 0, set()
    for cue_id in asked:
        if cue_id not in current:
            continue
        row = page._by_id.get(cue_id)
        if row is not None and any(move["ai"] and not move["reviewed"] for move in row.get("moves") or ()):
            row["moves"] = [move for move in row["moves"] if not move["ai"] or move["reviewed"]]
            touched.add(cue_id)
    for cue_id, moves in found.items():
        row = page._by_id.get(cue_id)
        if cue_id not in current or row is None or row["base"] != texts.get(cue_id):
            continue
        known = {move["id"]: move for move in row.get("moves") or ()}
        for move in moves:
            # What a local rule had said already: the AI's words stand in its place, an answer stays.
            move["reviewed"] = known.get(move["id"], {}).get("reviewed", False)
            known[move["id"]] = move
        row["moves"] = list(known.values())
        count += sum(not move["reviewed"] for move in moves)
        touched.add(cue_id)
    if touched:
        page._apply_filter(cue_ids=touched)
    return count
