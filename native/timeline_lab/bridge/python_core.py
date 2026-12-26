"""The shipping Python core behind the line protocol of timeline-lab.

One JSON object per line on stdin, one on stdout. Every edit goes through the
command the Studio window itself pushes, on the Studio's own undo stack, with
the project opened from a real project file.

What is NOT the shipping code (listed in ``composed_by_adapter`` and CONTRACT.md):

* the envelope: project id, base revision and repeated request ids are checked here;
* locked caption lanes are refused here for caption commands, as the window's
  controller does before it builds the command;
* ``set_rate``: the application has no command for it yet, so the change is made
  on a copy of the media and committed with the application's media command;
* the revision check of an AI cut proposal.
"""
import json
import os
import shutil
import sys
import tempfile
import traceback
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, os.environ.get('TIMELINE_LAB_SOURCE', str(ROOT)))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
HOME = tempfile.mkdtemp(prefix='timeline-lab-')     # nothing outside this folder is ever written
for name in ('HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME'):
    os.environ[name] = HOME

WIRE = os.fdopen(os.dup(1), 'w', encoding='utf-8', buffering=1 << 20)
os.dup2(2, 1)       # anything the application prints goes to stderr

from PySide6.QtCore import QEvent                                                    # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget                                  # noqa: E402

APP = QApplication.instance() or QApplication([])

from twobyteasr.projects import studio_project as sp                                 # noqa: E402
from twobyteasr.projects.document_read import read_cue_by_id                         # noqa: E402
from twobyteasr.projects.save_ownership import bind_studio_reader                    # noqa: E402
from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY, FrozenMap, StudioRevisionStore    # noqa: E402
from twobyteasr.projects.studio_runtime_state import state_for                       # noqa: E402
from twobyteasr.projects.studio_save import capture_manual_save                      # noqa: E402
from twobyteasr.recognition.cue_word_alignment import cue_words, normalized_content  # noqa: E402
from twobyteasr.studio import history_drawer_ui as history                           # noqa: E402
from twobyteasr.studio.studio_bilingual import ApplyTranslationSnapshotCommand, set_manual_translation  # noqa: E402
from twobyteasr.studio.subtitle_text_targets import entry_lookup                     # noqa: E402
from twobyteasr.studio.text_edit_submission import submit_text_changes               # noqa: E402
from twobyteasr.subtitle_rules import subtitle_translation as st                     # noqa: E402
from twobyteasr.timeline import media_clipboard, studio_clip_edit as edit            # noqa: E402
from twobyteasr.timeline import studio_commands as commands                          # noqa: E402
from twobyteasr.timeline import studio_media_pool as pool                            # noqa: E402
from twobyteasr.timeline.audio_keyframes import KEY as GAIN_KEY, Keyframe, edit_keyframe_command  # noqa: E402
from twobyteasr.timeline.clip_effect_command import property_command                 # noqa: E402
from twobyteasr.timeline.studio_caption_timeline import (DISABLED_KEY, KEY as CAPTIONS,             # noqa: E402
                                                         SetCaptionRippleCommand)
from twobyteasr.timeline.studio_media_commands import TrackStateCommand, media_graph_command        # noqa: E402
from twobyteasr.timeline.studio_selection import (ClipSelection, copy_selection_command,            # noqa: E402
                                                  delete_selection_command, move_selection_command)

MODE = os.environ.get('TIMELINE_LAB_CAPTIONS', 'auto')      # auto | legacy


class Refused(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Page(QWidget):
    """The parts of the Studio page that its commands look at."""

    def __init__(self, project):
        super().__init__()
        self.project = project
        self._revision_store = StudioRevisionStore(project)
        state_for(project).subscribe(self._revision_store.consume)
        self.undo_stack = history.HistoryStack(self)
        self.undo_stack.setUndoLimit(500)
        self.session = SimpleNamespace(project=project, undo_stack=self.undo_stack)

    def _changed(self, *_args, **_kwargs):
        pass


def write_project(contract, path):
    """A project file of the shipping format with the contract's content."""
    media = []
    for asset in contract['assets']:
        streams = [dict(index=0, codec_type='audio')] if asset['has_audio'] else []
        media.append(sp.MediaAsset(asset['asset_id'], f'/lab/{asset["asset_id"]}.mp4', duration_ms=asset['duration_ms'],
                                   audio_metadata={'has_audio': asset['has_audio'], 'streams': streams},
                                   video_metadata={'width': 1920, 'height': 1080}))
    first = media[0]
    project = sp.SubtitleProject(media=sp.StudioMedia(first.canonical_source, duration_ms=first.duration_ms),
                                 project_id=contract['project_id'], media_pool=media,
                                 render_settings={'_cue_domain': 'timeline'})
    groups = {}
    for number, lane in enumerate(contract['video_tracks']):
        clips = []
        for c in lane['clips']:
            effects = {'video_keyframes': {'opacity': [[k['source_ms'], k['permille'] / 1000, 'linear'] for k in c['keys']]}} if c['keys'] else {}
            clips.append(sp.VideoClip(c['id'], c['asset_id'], c['source_in_ms'], c['source_out_ms'], c['timeline_in_ms'],
                                      c['timeline_out_ms'], playback_rate=c['rate_milli'] / 1000,
                                      audio_enabled=c['audio_enabled'], effects=effects))
        project.video_tracks.append(sp.VideoTrack(lane['id'], lane['id'], clips, locked=lane['locked'], z_index=number))
    gains = {}
    for number, lane in enumerate(contract['audio_tracks']):
        pair = lane['linked_video_track_id']
        if pair:
            # The name the application gives a group that it made itself.
            groups[lane['id']] = sp.AVTrackGroup(f"av-{pair.lower()}-{lane['id'].lower()}", pair, lane['id'])
        clips = [sp.AudioClip(c['id'], c['asset_id'], c['source_in_ms'], c['source_out_ms'], c['timeline_in_ms'], c['timeline_out_ms'],
                              linked_video_clip_id=c['linked_video_clip_id'],
                              link_group_id=groups[lane['id']].id if c['linked_video_clip_id'] else '',
                              playback_rate=c['rate_milli'] / 1000) for c in lane['clips']]
        project.audio_tracks.append(sp.AudioTrack(lane['id'], lane['id'], clips, locked=lane['locked'], z_index=number,
                                                  linked_video_track_id=pair))
        if lane['gain_keys']:
            gains[lane['id']] = {'manual': [[k['time_ms'], k['centi_db'] / 100, 'linear'] for k in lane['gain_keys']]}
    project.av_track_groups = list(groups.values())
    receipts, manual, rendered, records = {}, {}, {}, {}
    for c in contract['cues']:
        project.cues.append(sp.StudioCue(c['id'], c['start_ms'], c['end_ms'], c['text'], speaker_id=c['speaker_id'],
                                         original_text=c['text']))
        words = [dict(w, evidence_ref='') for w in c['words']]
        reason = 'exact_token_text' if words else 'missing_word_timestamps'
        receipts[c['id']] = dict(source_cue_id=c['id'], source_start_ms=c['start_ms'], source_end_ms=c['end_ms'],
                                 source_path=first.canonical_source, evidence_refs=[], text=c['text'], word_alignment=reason,
                                 words=words, word_base_interval=[c['start_ms'], c['end_ms']],
                                 word_base_words=[dict(w) for w in words], word_base_alignment=reason)
        if c['manual_text']:
            manual[c['id']] = c['text']
        if c['translation']:
            rendered[c['id']] = c['translation']
            records[c['id']] = st._record(c['translation'], c['text'],
                                          origin=st.ORIGIN_MANUAL if c['manual_translation'] else st.ORIGIN_AI)
    if contract.get('language'):
        project.generation_metadata['language'] = {'requested': contract['language'], 'code': contract['language']}
    state = project.studio_state
    state[CAPTIONS] = {'version': 1, 'source_archive': [], 'instances': receipts}
    if manual:
        state['manual_caption_text'] = manual
    if gains:
        state[GAIN_KEY] = gains
    if contract['locked_speakers']:
        state['locked_speakers'] = list(contract['locked_speakers'])
    if contract['ripple_off_speakers']:
        state[DISABLED_KEY] = list(contract['ripple_off_speakers'])
    # The person has turned the automatic end times off; otherwise the
    # application moves caption ends by an editorial rule after an edit.
    project.generation_metadata['display_overlap_audit'] = {'status': 'user_undone'}
    if records:
        st._ensure_container(project)['records'].update(records)
        project.generation_metadata['translations'] = rendered
    return sp.save_project(project, path)


def word_text(text, word):
    """The application shows a word by its place in the caption; the text it keeps
    beside that is the heard form, in small letters and without apostrophes."""
    shown = text[word.char_start:word.char_end]
    return shown if normalized_content(shown) == normalized_content(word.text) else word.text


def contract_view(revision):
    """The contract's project out of the payload a save would write.

    The journal of the history is left out: nothing here reads it, and it is
    most of a file after some hundred steps. It is judged by walking it."""
    state = revision.studio_state
    if isinstance(state, FrozenMap):
        revision = replace(revision, studio_state=FrozenMap(tuple(item for item in state.items if item[0] != EDIT_JOURNAL_KEY)))
    payload = revision.to_payload()
    state, meta = payload['studio_state'], payload['generation_metadata']
    pairs = {g['audio_track_id']: g['video_track_id'] for g in payload.get('av_track_groups', ()) if g.get('linked', True) and g.get('video_track_id')}
    curves = state.get(GAIN_KEY, {})
    manual, disabled = state.get('manual_caption_text') or {}, state.get(DISABLED_KEY) or ()
    rendered, records = meta.get('translations') or {}, (meta.get('translation_records') or {}).get('records') or {}
    shadow = SimpleNamespace(studio_state=state, render_settings=payload['render_settings'], asr_evidence=payload.get('asr_evidence') or {},
                             generation_metadata=meta)
    out = dict(project_id=payload['project_id'], assets=[
        dict(asset_id=a['asset_id'], duration_ms=a['duration_ms'], has_audio=bool(a['audio_metadata'].get('has_audio')))
        for a in payload['media_pool']], video_tracks=[], audio_tracks=[], cues=[],
        locked_speakers=list(state.get('locked_speakers') or ()), ripple_off_speakers=list(disabled))
    if meta.get('language'):
        out['language'] = meta['language']['code']
    for lane in payload['video_tracks']:
        out['video_tracks'].append(dict(id=lane['id'], locked=lane['locked'], clips=[dict(
            {k: c[k] for k in ('id', 'asset_id', 'source_in_ms', 'source_out_ms', 'timeline_in_ms', 'timeline_out_ms', 'audio_enabled')},
            rate_milli=round(c['playback_rate'] * 1000),
            keys=[dict(source_ms=k[0], permille=round(k[1] * 1000)) for k in ((c.get('effects') or {}).get('video_keyframes') or {}).get('opacity', ())])
            for c in lane['clips']]))
    for lane in payload['audio_tracks']:
        out['audio_tracks'].append(dict(id=lane['id'], locked=lane['locked'], linked_video_track_id=pairs.get(lane['id'], ''), clips=[dict(
            {k: c[k] for k in ('id', 'asset_id', 'source_in_ms', 'source_out_ms', 'timeline_in_ms', 'timeline_out_ms', 'linked_video_clip_id')},
            rate_milli=round(c['playback_rate'] * 1000)) for c in lane['clips']],
            gain_keys=[dict(time_ms=k[0], centi_db=round(k[1] * 100)) for k in (curves.get(lane['id']) or {}).get('manual', ())]))
    for row in payload['cues']:
        cue = SimpleNamespace(**row)
        words, _reason = cue_words(shadow, cue)
        record = records.get(cue.id) or {}
        out['cues'].append(dict(id=cue.id, start_ms=cue.start_ms, end_ms=cue.end_ms, text=cue.text, speaker_id=cue.speaker_id,
                                manual_text=cue.id in manual,        # as protected_reasr_ids asks
                                words=[dict(text=word_text(cue.text, w), char_start=w.char_start, char_end=w.char_end, start_ms=w.start_ms, end_ms=w.end_ms) for w in words],
                                translation=rendered.get(cue.id) or '',
                                manual_translation=bool(rendered.get(cue.id)) and record.get('origin') == st.ORIGIN_MANUAL))
    return out


class Core:
    revision = 0

    def __init__(self):
        self.folder = Path(HOME) / 'project'
        self.page = None
        self.problems = []
        sys.excepthook = lambda kind, value, tb: self.problems.append((value, ''.join(traceback.format_exception(kind, value, tb)[-6:])))

    # ---- protocol ----

    def ask_capabilities(self, _request):
        everything = ['ripple_start', 'ripple_end', 'split_at', 'split_clip', 'split_audio', 'trim_clip', 'move_clips', 'move_selection',
                      'delete_selection', 'copy_selection', 'clipboard_copy', 'clipboard_paste', 'ripple_ranges', 'move_to_track', 'set_rate',
                      'relink_asset', 'set_track_lock', 'detach_audio', 'set_speaker_lock', 'set_caption_ripple', 'set_video_key',
                      'delete_video_key', 'set_gain_key', 'delete_gain_key', 'split_cue', 'merge_cues', 'delete_cues', 'add_cue',
                      'edit_word', 'set_cue_interval', 'shift_cues', 'set_translation', 'start_translate', 'start_proofread',
                      'start_ai_cut', 'deliver_job', 'undo', 'redo', 'checkout']
        version = json.loads((ROOT / '2byteasr_version.json').read_text(encoding='utf-8'))
        version = version.get('version') or version
        known = os.environ.get('TIMELINE_LAB_KNOWN')
        known = KNOWN if known is None else [k for k in known.split(',') if k]
        return dict(core_name=f'2ByteASR Python core {version} ({MODE} captions)', is_production_code=True, commands=everything,
                    composed_by_adapter=['set_rate', 'start_ai_cut', 'stale_revision', 'future_revision', 'wrong_project', 'resend', 'reused_request_id'],
                    native_envelope=False, persistence=True, copies=True, known_differences=known)

    def ask_open(self, request):
        shutil.rmtree(self.folder, ignore_errors=True)
        self.folder.mkdir(parents=True)
        self.path = write_project(request['project'], self.folder / 'lab.2byteproj')
        self.revision, self.nodes, self.copy = 0, {}, None
        self.load()
        self.nodes[0] = history.journal(self.page.project)['head']
        return self.shown()

    def ask_submit(self, request):
        envelope = request['envelope']
        command = envelope['command']
        try:
            if envelope['project_id'] != self.page.project.project_id:
                raise Refused('wrong_project', 'made for another project')
            if envelope['request_id'] in self.done:
                if self.done[envelope['request_id']] != command:
                    raise Refused('invalid', 'this request id belongs to another command')
                return self.shown(answer=dict(outcome='duplicate', revision=self.revision))
            if envelope['base_revision'] != self.revision:
                raise Refused('stale', f'based on {envelope["base_revision"]}, now {self.revision}')
            sent = json.loads(json.dumps(command))
            head = history.journal(self.page.project)['head']
            silent = self.perform(command.pop('op'), command)
            if not silent and head == history.journal(self.page.project)['head'] and self.view() == self.last:
                raise Refused('nothing', 'the application did not take it for an edit')
        except Refused as error:
            return self.shown(answer=dict(outcome='rejected', reject=dict(code=error.code, message=str(error))))
        except ValueError as error:       # how the application refuses an edit; anything else is a crash
            return self.shown(answer=dict(outcome='rejected', reject=dict(code='invalid', message=f'{type(error).__name__}: {error}'[:300])))
        except KeyError as error:         # track_by_id and its like name what they did not find
            if error.args[0] not in sent.values():
                raise
            return self.shown(answer=dict(outcome='rejected', reject=dict(code='not_found', message=f'no {error.args[0]}')))
        if not silent:
            self.revision += 1
            self.done[envelope['request_id']] = sent
            self.nodes[int(envelope['request_id'])] = history.journal(self.page.project)['head']
        return self.shown(answer=dict(outcome='committed', revision=self.revision))

    def ask_reopen(self, _request):
        self.save(self.path)
        self.load()
        return self.shown()

    def ask_copy_project(self, _request):
        """What a background save holds on to while the person keeps editing."""
        self.copy = capture_manual_save(self.page, self.page.project, 0)
        return {}

    def ask_read_copy(self, _request):
        return dict(project=contract_view(self.copy))

    # ---- project ----

    def save(self, path):
        revision = capture_manual_save(self.page, self.page.project, 0)
        sp.save_project_revision(revision, path)

    def load(self):
        project = sp.load_project(self.path)
        bind_studio_reader(project)
        owner = vars(project).get('_formal_owner')
        if MODE == 'legacy' and owner is not None:
            owner.retire()
        if self.page is not None:
            self.page.undo_stack.clear()
            self.page.deleteLater()
            # Without a running event loop nothing else would delete it.
            APP.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.page = Page(project)
        self.done, self.jobs, self.clipboard = {}, {}, None
        self.sync_locks()

    def view(self):
        return contract_view(capture_manual_save(self.page, self.page.project, 0))

    def shown(self, **more):
        APP.processEvents()
        self.last = self.view()
        return dict(revision=self.revision, project=self.last, **more)

    # ---- commands ----

    def sync_locks(self):
        self.locked = set(self.page.project.studio_state.get('locked_speakers') or ())

    def push(self, command):
        stack = self.page.undo_stack
        self.problems.clear()
        stack.push(command)
        # Two edits of one caption in a row are one undo step for a person who
        # keeps typing; the lab's edits are separate actions.
        commands.seal_undo_merge(stack)
        outcome = getattr(command, 'outcome', None)
        if isinstance(outcome, dict) and outcome.get('error'):
            raise RuntimeError(f'the command reported {outcome["error"]!r}')
        self.check_problems()

    def check_problems(self):
        if self.problems:
            error, text = self.problems[0]
            raise RuntimeError(f'raised inside the undo stack: {type(error).__name__}: {error}\n{text}')

    def cue(self, identity):
        try:
            return read_cue_by_id(self.page.project, identity)
        except KeyError:
            raise Refused('not_found', f'no caption {identity}')

    def open_cues(self, identities):
        """Captions the window lets a person edit."""
        rows = [self.cue(i) for i in identities]
        if any(c.speaker_id in self.locked for c in rows):
            raise Refused('locked', 'the caption lane is locked')
        return rows

    def clip(self, track, clip):
        lane = next((t for t in self.page.project.video_tracks if t.id == track), None)
        found = next((c for c in lane.clips if c.id == clip), None) if lane else None
        if found is None:
            raise Refused('not_found', f'no clip {clip} on {track}')
        return lane, found

    def selection(self, value):
        return ClipSelection(set(value.get('video', ())), set(value.get('audio', ())), set(value.get('cues', ())), alone=value.get('alone', False))

    def perform(self, op, a):
        project, stack = self.page.project, self.page.undo_stack
        locks = dict(locked_speakers=set(self.locked))
        push = self.push
        if op in ('ripple_start', 'ripple_end'):
            push(edit.playhead_edit_command(project, op, a['at'], target_track_id=a.get('track') or '', **locks))
        elif op == 'split_at':
            push(edit.playhead_edit_command(project, 'split', a['at'], **locks))
        elif op == 'split_clip':
            push(edit.clip_edit_command(project, a['track'], 'split', clip_id=a['clip'], time_ms=a['at'], **locks))
        elif op == 'split_audio':
            # Production looks the clip up without a word for one that is gone (StopIteration).
            if not any(c.id == a['clip'] for t in project.audio_tracks if t.id == a['track'] for c in t.clips):
                raise Refused('not_found', 'no such sound on this lane')
            push(edit.split_audio_command(project, a['track'], a['clip'], a['at']))
        elif op == 'trim_clip':
            push(edit.clip_edit_command(project, a['track'], 'trim', clip_id=a['clip'], start=a['start'], end=a['end'], **locks))
        elif op == 'move_clips':
            push(edit.clip_edit_command(project, a['track'], 'move', clip_id=a['clip'], start=a['start'], clip_ids=a.get('also', ()), **locks))
        elif op == 'move_selection':
            push(move_selection_command(project, self.selection(a['selection']), a['delta'], **locks))
        elif op == 'delete_selection':
            push(delete_selection_command(project, self.selection(a['selection']), **locks))
        elif op == 'copy_selection':
            push(copy_selection_command(project, self.selection(a['selection']), a['delta'], **locks))
        elif op == 'clipboard_copy':
            self.clipboard = media_clipboard.capture(project, self.selection(a['selection']), locks['locked_speakers'])
            return True
        elif op == 'clipboard_paste':
            if self.clipboard is None:
                raise Refused('nothing', 'the clipboard is empty')
            push(media_clipboard.paste_command(project, self.clipboard, a['at'], locked=locks['locked_speakers']))
        elif op == 'ripple_ranges':
            push(edit.ripple_ranges_command(project, a['ranges'], include_independent_audio=a['independent_audio'], **locks))
        elif op == 'move_to_track':
            push(edit.reassign_clips_command(project, a['from'], a['to'], a['clips'], start=a['start'], **locks))
        elif op == 'set_rate':
            self.set_rate(a['track'], a['clip'], a['rate_milli'])
        elif op == 'relink_asset':
            old = next((m for m in project.media_pool if m.asset_id == a['asset']), None)
            if old is None:
                raise Refused('not_found', 'no such asset')
            if a['duration_ms'] <= 0:
                raise Refused('range', 'a file without length')
            streams = [dict(index=0, codec_type='audio')] if old.audio_metadata.get('has_audio') else []
            identity = dict(duration_ms=a['duration_ms'], has_audio=bool(streams), audio_streams=streams, has_video=True, width=1920, height=1080)
            push(media_graph_command(project, '重新链接素材', lambda w: pool.relink_media_asset(
                w, a['asset'], f'/lab/{a["asset"]}-{a["duration_ms"]}.mp4', identity=identity)))
        elif op == 'set_track_lock':
            kind = project.video_tracks if a['lane'] == 'video' else project.audio_tracks
            if not any(t.id == a['track'] for t in kind):
                raise Refused('not_found', 'no such lane')

            def switch(working):
                if a['lane'] == 'video':
                    pool.set_video_track_state(working, a['track'], locked=a['locked'])
                else:
                    next(t for t in working.audio_tracks if t.id == a['track']).locked = a['locked']
            push(TrackStateCommand(project, '锁定轨道', switch))
        elif op == 'detach_audio':
            push(media_graph_command(project, '分离音频', lambda w: pool.detach_clip_audio(w, a['track'], a['clip'])))
        elif op == 'set_speaker_lock':
            (self.locked.add if a['locked'] else self.locked.discard)(a['speaker'])
            project.studio_state['locked_speakers'] = sorted(self.locked)      # studio/timeline_selection.py:205
        elif op == 'set_caption_ripple':
            push(SetCaptionRippleCommand(project, a['speaker'], a['follows']))
        elif op in ('set_video_key', 'delete_video_key'):
            self.video_key(op, a)
        elif op in ('set_gain_key', 'delete_gain_key'):
            if op == 'set_gain_key':
                if a['time_ms'] < 0:
                    raise Refused('range', 'negative time')
                push(edit_keyframe_command(project, a['track'], point=Keyframe(a['time_ms'], a['centi_db'] / 100, 'linear')))
            else:
                push(edit_keyframe_command(project, a['track'], previous_ms=a['time_ms']))
        elif op == 'split_cue':
            cue, = self.open_cues([a['cue']])
            left, right = cue.text[:a['chars']], cue.text[a['chars']:]
            if not left.strip() or not right.strip():       # as every place in the window that divides a caption
                raise Refused('range', 'both halves need text')
            push(commands.split_cue_command(project, cue.id, a['at'], left, right))
        elif op == 'merge_cues':
            self.open_cues(a['cues'])
            push(commands.merge_cues_command(project, a['cues']))
        elif op == 'delete_cues':
            self.open_cues(a['cues'])
            push(commands.delete_cues_command(project, a['cues']))
        elif op == 'add_cue':
            if a['speaker'] in self.locked:
                raise Refused('locked', 'the caption lane is locked')
            if a['start'] < 0 or a['end'] <= a['start'] or not a['text'].strip():
                raise Refused('range', 'a caption needs text and time')
            self.serial = getattr(self, 'serial', 0) + 1
            push(commands.add_cue_command(project, sp.StudioCue(f'added-{self.serial}', a['start'], a['end'], a['text'],
                                                               speaker_id=a['speaker'], original_text=a['text'])))
        elif op == 'edit_word':
            cue, = self.open_cues([a['cue']])
            words, _ = cue_words(project, cue)
            if a['word'] >= len(words):
                raise Refused('not_found', 'no such word')
            if not a['text'].strip():
                raise Refused('range', 'a word needs text')
            word = words[a['word']]
            text = cue.text[:word.char_start] + a['text'] + cue.text[word.char_end:]
            push(commands.SetCueFieldsCommand(project, cue.id, {'text': text}, '修改字幕文字'))
        elif op == 'set_cue_interval':
            self.open_cues([a['cue']])
            if a['speaker'] in self.locked:
                raise Refused('locked', 'the caption lane is locked')
            value = SimpleNamespace(start_ms=a['start'], end_ms=a['end'], speaker_id=a['speaker'])
            push(commands.EditCueIntervalsCommand(project, {a['cue']: value}))
        elif op == 'shift_cues':
            for identity in a['cues']:
                self.cue(identity)
            push(move_selection_command(project, ClipSelection(cue_ids=set(a['cues'])), a['delta'], **locks))
        elif op == 'set_translation':
            cue, = self.open_cues([a['cue']])
            self.problems.clear()
            before = stack.index()
            if not set_manual_translation(self.page, cue.id, a['text']):
                raise Refused('nothing', 'the translation is this already')
            self.check_problems()
            assert stack.index() == before + 1 or before == 500
        elif op == 'start_job':
            self.start_job(a['job'], a['request'])
            return True
        elif op == 'deliver_job':
            self.deliver_job(a['job'])
        elif op == 'undo':
            if not stack.canUndo():
                raise Refused('nothing', 'nothing to undo')
            self.problems.clear()
            stack.undo()
            self.check_problems()
        elif op == 'redo':
            if not stack.canRedo():
                raise Refused('nothing', 'nothing to redo')
            self.problems.clear()
            stack.redo()
            self.check_problems()
        elif op == 'checkout':
            if a['node'] not in self.nodes:
                raise Refused('not_found', 'no such point in the history')
            self.problems.clear()
            if not stack.checkout(self.nodes[a['node']]):
                raise Refused('nothing', 'already there')
            self.check_problems()
        else:
            raise RuntimeError(f'{op} is not connected')
        return False

    def set_rate(self, track, clip, rate):
        project = self.page.project
        lane, _ = self.clip(track, clip)
        edit._editable(project, track, clip_ids=(clip,))
        if not 10 <= rate <= 8000:
            raise Refused('range', 'rate outside 0.01-8')
        working = edit._working_copy(project)
        lane = pool.track_by_id(working, track)
        found = next(c for c in lane.clips if c.id == clip)
        found.playback_rate = rate / 1000
        length = found.source_out_ms - found.source_in_ms
        found.timeline_out_ms = found.timeline_in_ms + max(1, round(Fraction(length * 1000, rate)))
        lane.clips.sort(key=lambda c: (c.timeline_in_ms, c.id))
        self.push(edit._finalize_edit(project, working, '改变速度', locked_speakers=set(self.locked)))

    def video_key(self, op, a):
        project = self.page.project
        lane, clip = self.clip(a['track'], a['clip'])
        if edit.video_track_locked(project, lane):
            raise Refused('locked', 'the lane is locked')
        curves = dict(clip.effects.get('video_keyframes') or {})
        keys = {k[0]: k for k in curves.get('opacity', ())}
        if op == 'set_video_key':
            limit = next(m.duration_ms for m in project.media_pool if m.asset_id == clip.asset_id)
            if a['source_ms'] not in keys and not 0 <= a['source_ms'] <= limit:
                raise Refused('range', 'outside the source')
            keys[a['source_ms']] = [a['source_ms'], a['permille'] / 1000, 'linear']
        elif keys.pop(a['source_ms'], None) is None:
            raise Refused('not_found', 'no key here')
        curves['opacity'] = [keys[k] for k in sorted(keys)]
        after = {k: v for k, v in curves.items() if v} or None
        self.push(property_command(project, lane.id, clip.id, 'video_keyframes', clip.effects.get('video_keyframes'), after, '关键帧'))

    def start_job(self, job, request):
        project = self.page.project
        if request['kind'] == 'cut':
            self.jobs[job] = ('cut', self.revision, request['ranges'])
            return
        rows = [self.cue(i) for i in request['cues']]
        if request['kind'] == 'proofread':
            seen = entry_lookup(project, cue_ids={c.id for c in rows}, mode='original')
            self.jobs[job] = ('proofread', dict(zip(request['cues'], request['texts'])), seen)
            return
        source = st.translation_source(project)
        # The same inputs that ``translate_cues`` freezes for its result.
        bounds = {c.id: (c.start_ms, c.end_ms, c.speaker_id) for c in source.cues}
        context = {i: st.context_identity(source, i, 3) for i in request['cues']}

        def result():
            made = st.TranslationResult(source.target_at_start, 'lab', 'lab', project_instance=source.project_instance,
                                        project_id=source.project_id, content_revisions=dict(source.content_revisions),
                                        revisions=dict(source.revisions), baseline_records=dict(source.records),
                                        target_at_start=source.target_at_start, requested=tuple(request['cues']),
                                        source_bounds=dict(bounds), context_identities=dict(context), context_cues=3,
                                        source_language_at_start=source.language,
                                        sources={c.id: c.text for c in rows})
            for cue, text in zip(rows, request['texts']):
                made.translations[cue.id] = st.TranslatedItem(cue.id, text, cue.text, st.source_sha(cue.text), '')
            return made
        rows = [SimpleNamespace(id=c.id, text=c.text) for c in rows]
        self.jobs[job] = ('translate', result)

    def deliver_job(self, job):
        project = self.page.project
        if job not in self.jobs:
            raise Refused('not_found', 'no such job')
        kind, *rest = self.jobs[job]
        if kind == 'cut':
            revision, ranges = rest
            if revision != self.revision:
                raise Refused('stale', 'the timeline changed since the proposal')
            self.push(edit.ripple_ranges_command(project, ranges, locked_speakers=set(self.locked), label='AI 剪辑提案'))
        elif kind == 'translate':
            result = rest[0]()
            before, after = st.apply_translation_result(project, result, commit=False)
            if not result.translations or before == after:
                raise Refused('stale', f'nothing was written: {result.discarded}')
            self.push(ApplyTranslationSnapshotCommand(project, before, after, sorted(result.translations), label='AI 翻译字幕',
                                                      refresh_text_ids=result.translations))
        else:
            values, seen = rest
            before = self.page.undo_stack.index()
            self.problems.clear()
            result = submit_text_changes(self.page, values, seen, label='听校', review_receipt={
                'kind': 'proofread_workspace_apply', 'source': 'user_confirmed', 'operation': '听校'})
            commands.seal_undo_merge(self.page.undo_stack)
            self.check_problems()
            if result.error:
                raise RuntimeError(result.error)
            if not result.changed:
                raise Refused('stale', f'nothing was written: {result.states}')
            assert self.page.undo_stack.index() == before + 1 or before == 500


# Differences between this core and the contract that are already reported
# (REPORT.md). The generator steers around each one and counts it.
KNOWN = ['adjacent_replaced_words', 'main_asset_takes_timeline_length', 'history_closed_after_manual_translation_and_reopen',
         'history_misses_adopted_corrections', 'history_closed_after_undone_text_edit', 'background_results_on_locked_captions',
         'detach_changes_locked_sound_lane', 'relink_changes_locked_lanes', 'paste_past_the_end_of_a_replaced_file',
         'manual_mark_lost_when_captions_divide_or_join', 'joining_moved_captions_loses_word_times']


def main():
    core = Core()
    for line in sys.stdin:
        request = json.loads(line)
        try:
            reply = dict(ok=getattr(core, 'ask_' + request['ask'])(request))
        except Exception as error:      # noqa: BLE001 - reported to the lab as a fault of the core
            reply = dict(fault=f'{type(error).__name__}: {error}\n{"".join(traceback.format_tb(error.__traceback__)[-4:])}')
        json.dump(reply, WIRE, ensure_ascii=False, separators=(',', ':'))
        WIRE.write('\n')
        WIRE.flush()


if __name__ == '__main__':
    try:
        main()
    finally:
        shutil.rmtree(HOME, ignore_errors=True)
