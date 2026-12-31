"""What the AI changed: list it, take one thing back, the editing guide (2026-12-22); what the user says about it
(``timeline/ai_review``): read their notes with a picture each, answer them (2026-12-23)."""
from __future__ import annotations

from .mcp_bridge import BridgeError

EDIT_OPERATIONS = frozenset({"get_editing_guide", "list_edits", "withdraw_edits", "list_notes", "answer_notes"})
WITH_MS = 500           # a sound that starts this near to an edit came in with it: the flip of a card, the whoosh of a push-in
STATES = {"on": "在时间轴上", "deleted": "用户删掉了", "removed": "AI 后来自己删掉了", "withdrawn": "已撤掉", "fixed": "只能用 Ctrl+Z 退回", "old": "太久以前，只能手动改"}


class EditOperations:
    """Mixed into the production service next to the layer and cut operations."""
    _notes_told = {}                        # what the AI was told each note says: an answer is to those words; and what
                                            # there was when it first read them, for 「done」 has to have changed it: the
                                            # film, how often an AI had written, which of its edits stood

    def op_get_editing_guide(self, video_type="", about=""):
        """Reading only: needs MCP access, not 允许修改, and no open project."""
        from ..timeline import code_clip_guide, editing_guide
        self.require_access()
        if about == "code_clip":
            return code_clip_guide.guide()
        if about:
            raise BridgeError("bad_params", "about 只能是 code_clip，或留空")
        return editing_guide.guide(video_type)

    def op_list_edits(self, project_id="", revision=None, state="", start_s=None, end_s=None):
        """What the AI changed in the open project, in film order, and what the person did since."""
        from ..timeline import ai_review, cut_compile, edit_ledger
        from .production_layers import _stretch
        self.require_access()
        page, project = self.bridge._project()
        if project_id and project_id != project.project_id:
            raise BridgeError("wrong_project", "当前工程与请求不一致。")
        if state and state not in STATES:
            raise BridgeError("bad_params", f"state 须是 {'、'.join(STATES)} 之一，或留空")
        first, last = _stretch(start_s, end_s)
        rows = [dict(row, state="deleted" if row["gone"] else "removed" if row["off"] else row["state"])
                for row in edit_ledger.rows(project)]
        rows = [row for row in rows if (not state or row["state"] == state) and row["start_ms"] < last
                and (row["end_ms"] > first or row["start_ms"] >= first)]
        table = edit_ledger.read(project)
        clips, locked = cut_compile.user_clips(project, table, (first, last)), ai_review.locked(project)
        here = {clip.id for track in project.audio_tracks for clip in track.clips}
        sounds = {change["id"]: part["id"] for change in table["changes"] if len(change["parts"]) == 1      # move_clip takes it
                  for part in change["parts"] if part["kind"] == "audio" and not part["field"] and part["before"] is None}
        self.bridge.book.read(project, self.bridge.revision).shown(first, last, ids={clip["id"] for clip in clips})
        return {**self.snapshot(page, project), "states": STATES, "edits": [
            {"id": row["id"], "start_s": round(row["start_ms"] / 1000, 3), "end_s": round(row["end_ms"] / 1000, 3),
             "what": row["what"], "why": row["why"], "state": row["state"],
             **({"shot": row["shot"]} if row["shot"] else {}),
             **({"clip_id": sounds[row["id"]]} if row["state"] == "on" and sounds.get(row["id"]) in here else {}),
             **({"locked": True} if row["id"] in locked else {}),
             **({"changed_by_user": row["hand"]} if row["hand"] and not row["gone"] else {})} for row in rows],
            "user_clips": clips}

    def op_withdraw_edits(self, project_id, revision, ids, asked=False):
        """Take back some of the AI's own edits as one undo step; what the person changed since stays."""
        from ..timeline import edit_ledger
        from ..timeline.edit_ledger_commands import NEWER, withdraw_command
        from .production_layers import _refresh, _refresh_cut
        if not isinstance(ids, list) or not ids:
            raise BridgeError("bad_params", "ids 须是 list_edits 给出的编号列表，如 [\"e4\"]")
        page, project, seen = self.require_known(project_id, revision)      # the list itself knows what a person changed
        meanwhile = self.meanwhile(seen, project)
        if edit_ledger.newer(project):
            raise BridgeError("newer_edits", NEWER)
        command, result = withdraw_command(project, ids, force=bool(asked), by="ai")
        if command is not None:
            page.undo_stack.push(command)
            _refresh_cut(page)              # clips came, went, moved or changed length
            _refresh(page, int(getattr(page.timeline, "playhead_ms", 0) or 0), False)
        return {**self.snapshot(page, project), "withdrawn": result["taken"],
                "kept": [{"id": identity, "why": why} for identity, why in result["kept"]],
                "undoable": command is not None, **meanwhile}

    def op_list_notes(self, project_id="", revision=None, ids=None, pictures=True, ticket=""):
        """The notes the user left on the film and what they locked; ``pictures``: a ticket for one of each note as well."""
        from ..timeline import ai_review, edit_ledger
        from ..timeline.ai_review_commands import NEWER, writes
        from . import this_moment
        from .production import fingerprint
        from .production_layers import _seconds
        from .production_look import MOST_PICTURES
        from .puppet_observer import told
        self.require_access()
        if ticket:                                      # the stdio process asks whether the pictures are ready
            return told(self._look_tickets, ticket)
        page, project = self.bridge._project()
        if project_id and project_id != project.project_id:
            raise BridgeError("wrong_project", "当前工程与请求不一致。")
        if ai_review.newer(project):
            raise BridgeError("newer_edits", NEWER)
        if ids is not None and (not isinstance(ids, list) or not ids):
            raise BridgeError("bad_params", "ids 须是意见编号的列表，如 [\"n2\"]；不写就是还没处理的全部意见")
        notes = ai_review.notes(project) if ids else ai_review.notes(project, ("open", "handed"))
        if ids:
            unknown = [str(name) for name in ids if name not in {note["id"] for note in notes}]
            if unknown:
                raise BridgeError("bad_params", f"没有意见「{'、'.join(unknown)}」，不写 ids 就会列出还没处理的")
            notes = [note for note in notes if note["id"] in ids]
        edits = edit_ledger.rows(project) if notes else []
        lasting = ai_review.lasting(project, rows=edits) if notes else {}
        sounds = {row["id"] for row in edits if row["about"].startswith("sound:")}
        away = ai_review.was_there(project, notes, lasting) if notes else {}
        shown = [note for note in notes if note["at_ms"] is not None] if pictures else []
        shown, late = shown[:MOST_PICTURES], shown[MOST_PICTURES:]
        rows, numbers = [], {note["id"]: number for number, note in enumerate(shown, 1)}
        for note in notes:
            at, box = note["at_ms"], ai_review.box(note["ring"])
            row = {"id": note["id"], "at_s": None if at is None else _seconds(at), "text": note["text"], "state": note["state"]}
            if box:
                left, top, wide, high = box
                row["where"] = {name: round(100 * value, 1) for name, value in zip("xywh", (left + wide / 2, top + high / 2, wide, high))}
                aim = None if at is None else this_moment.aimed(project, round(at), left + wide / 2, top + high / 2)
                row.update({"aim": dict(zip("xy", aim))} if aim else {})
            there = {name for name, (first, last) in lasting.items() if at is not None and first <= at < last}
            came = [lasting[name][0] for name in there - sounds]        # a sound that came in with one of them is part of it
            row["edits_there"] = [name for name, (first, _last) in lasting.items()
                                  if name in there or name in sounds and any(abs(first - start) <= WITH_MS for start in came)]
            if away.get(note["id"]):
                row["was_there"] = [{**{name: value for name, value in thing.items() if name not in ("start_ms", "end_ms")},
                                     **({} if "gone" in thing else {"start_s": _seconds(thing["start_ms"]), "end_s": _seconds(thing["end_ms"])})}
                                    for thing in away[note["id"]]]
            if note["answer"]:
                row["answer"] = note["answer"]
            if note["id"] in numbers:
                row["picture"] = numbers[note["id"]]
            rows.append(row)
        now = (fingerprint(project, (ai_review.KEY, edit_ledger.KEY)), writes(project),
               frozenset(row["id"] for row in edits if row["state"] == "on")) if notes else ()
        for note in notes:
            key, words = (project.project_id, note["id"]), (note["text"], note["ring"], note.get("at"))
            told = self._notes_told.get(key)            # read once more after the work: still compared with before it
            self._notes_told = {**self._notes_told, key: told if told and told[0] == words else (words, *now)}
        return {"project_id": project.project_id, "revision": self.bridge.revision, "notes": rows,
                "locked": [{"edit_id": row["edit"], "start_s": _seconds(row["start_ms"]), "end_s": _seconds(row["end_ms"]),
                            "what": row["what"], **({"framing_held_to_s": _seconds(row["held_ms"])} if row["held_ms"] else {})}
                           for row in ai_review.stretches(project)],
                **({"pictures_note": f"一次最多 {MOST_PICTURES} 张图，{'、'.join(note['id'] for note in late)} 没有图；"
                                     "先把它们写进 ids 再要一次，都看完了再动手：改过取景以后，圈会对不上"} if late else {}),
                **({"ticket": self.note_pictures(page, project, shown)} if shown else {})}

    def op_answer_notes(self, project_id, revision, answers):
        """What the AI did about the user's notes, or why it did not, as one undo step."""
        from ..timeline import ai_review, edit_ledger
        from ..timeline.ai_review_commands import answer_command, writes
        from .production import fingerprint
        page, project, seen = self.require_known(project_id, revision)
        meanwhile = self.meanwhile(seen, project)
        if not isinstance(answers, list) or not answers or any(
                not isinstance(answer, dict) or answer.keys() - {"id", "done", "say", "edits"} or type(answer.get("done")) is not bool
                or not isinstance(answer.get("edits") or [], list) for answer in answers):
            raise BridgeError("bad_params", 'answers 须是列表，每条 {"id": "n2", "done": true 或 false, "say": "一句话", "edits": ["e4"]}；'
                                            "done 是有没有照着改，edits 可以不写")
        now = {note["id"]: (note["text"], note["ring"]) for note in ai_review.notes(project)}
        named = [str(answer.get("id")) for answer in answers]
        told = {name: self._notes_told.get((project.project_id, name)) for name in named if name in now}
        unread, again = [name for name, read in told.items() if read is None], [name for name, read in told.items() if read and read[0][:2] != now[name]]
        if unread:                                      # numbers begin at n1 in every project
            raise BridgeError("changed_by_user", f"意见 {'、'.join(unread)} 你还没读过，没有写入：先用 list_notes 读这个工程的意见，照着做，再回复")
        if again:
            raise BridgeError("changed_by_user", f"你读过以后用户改了意见 {'、'.join(again)}，没有写入：先用 list_notes 重新读，照新的意思做，再回复")
        film, wrote = fingerprint(project, (ai_review.KEY, edit_ledger.KEY)), writes(project)
        try:
            command = answer_command(project, answers, {name for name, read in told.items() if read[1] == film or read[2] == wrote},
                                     {name: read[3] for name, read in told.items()})
        except ValueError as error:
            raise BridgeError("newer_edits" if ai_review.newer(project) else "bad_params", str(error)) from None
        if command is not None:                         # the same answer once more is no step of its own
            page.undo_stack.push(command)
        claimed, unnamed = ([note["id"] for note in ai_review.notes(project) if note["id"] in told and note.get(doubt)]
                            for doubt in ("claimed", "unnamed"))
        return {**self.snapshot(page, project), "answered": named, "notes_waiting": ai_review.waiting(project),
                **({"nothing_changed": claimed, "nothing_changed_note": "你说改好了，可是从你读到这些意见起，你没有改动过工程，已经照实记成没改。"
                    "真的去改，再回一次，edits 写上为它做的修改；做不到就写 done=false 和原因"} if claimed else {}),
                **({"not_named": unnamed, "not_named_note": "这几条你没说是哪一处修改，用户会看到。是为它改的就再回一次，edits 写上编号"
                    "（撤掉的也写）；其实没改就写 done=false。字幕的修改没有编号，不用管"} if unnamed else {}),
                "undoable": command is not None, **meanwhile}
