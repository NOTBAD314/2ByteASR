"""Score the frozen W16 controls without online services or a user project.

Run from the W16 checkout as python -X utf8 -m tests.w16_offline_evaluation .
Predictions are hypothetical, never approved edits. Source and answer files are separate.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict
import hashlib
import json
from math import sqrt
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import wave

import numpy as np

from twobyteasr.glossary.terminology import GlossaryLibrary, GlossarySnapshot, TermEntry
from twobyteasr.projects.studio_project import project_from_runtime_cues
from twobyteasr.recognition.evidence_graph import build_graph, ConfidenceCalibration, HistoryHit, voice_decision
from twobyteasr.recognition.separation_gate import assess_separation, audition
from twobyteasr.recognition.speaker_vault import SpeakerVault, VoiceProfile
from twobyteasr.recognition.transcript_data import SubtitleCue
from twobyteasr.recognition.visual_glossary_bridge import VisualGlossary, VisualTerm

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests' / 'fixtures' / 'w16'
MANIFEST = 'aaddc27d54843af21566f50c600f64f11c845cb432193e4d58fb9be124591667'
FLAG = 'TWOBYTEASR_EVIDENCE_PROOFREAD'
SECONDARY = {
    'near-neighbours.npy': '11b7db904d25e3a6bb4feaf64a9e96994815fdfa5ac4c286c57b6d1c69b0a764',
    'secondary-observations.json': 'f0e48f3db71fce331751fc36ca16b20119a7e3700311efb9ebbcbedcee7fe801',
    'secondary-answers.json': '36ea79fafc28422a6a103470a05791069d86172e54f2b40b6ffa514a8919fe9b',
    'strangers.npy': '9be21fb09f930088f29867c5549ed2c699cdeb21d4c924e6558541284af64ba3',
}


def _read(name):
    return json.loads((FIXTURES / name).read_text(encoding='utf-8'))


def verify_inputs():
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    if digest(FIXTURES/'manifest.json') != MANIFEST:
        raise ValueError('manifest changed')
    meta = _read('manifest.json')
    for folder, group in ((FIXTURES, 'assets'), (ROOT, 'source_fixtures')):
        for name, expected in meta[group].items():
            if digest(folder/name) != expected:
                raise ValueError('fixture changed: ' + name)
    for name, expected in SECONDARY.items():
        if digest(FIXTURES/'confirmation'/name) != expected:
            raise ValueError('confirmation set changed: ' + name)
    return meta


def _name_trial(observation, calibration):
    """Only observations go to the candidate builder. Each trial has its own series glossary."""
    row = observation
    # Fixture coordinates are browser/Qt UTF-16 units. The graph uses Python code points.
    utf16 = row['text'].encode('utf-16-le')
    a, b = (len(utf16[:2*i].decode('utf-16-le')) for i in row['mention'])
    word = row['text'][a:b]
    # These are recorded observations only, not evidence about the W11 video below.
    p = project_from_runtime_cues(FIXTURES/(row['id'] + '.synthetic.mkv'),
                                  [SubtitleCue(1, 0., 1., row['text'], speaker='A')],
                                  initialize_layout=False)
    p.media.duration_ms = 3000
    cue = p.cues[0]
    cue.evidence_refs = ['segment:1']
    evidence = dict(text=cue.text, start_ms=0, end_ms=1000, speaker_id='A', primary_source='sensevoice')
    if 'alternate_asr' in row:
        evidence['qwen_asr_text'] = row['alternate_asr']
    p.asr_evidence = {'segment:1': evidence}
    if row.get('editor') == 'confirmed':
        p.studio_state['review_confirmations'] = {cue.id: '2027-01-01'}
    elif row.get('editor') == 'locked':
        p.studio_state['locked_cue_ids'] = [cue.id]
    elif row.get('editor') == 'manual':
        p.studio_state['manual_caption_text'] = {cue.id: cue.text}
    p.studio_state['series_binding'] = {'series_id':'campaign'}
    glossaries = tuple(GlossaryLibrary('book-'+str(i), '系列', '1', (
        TermEntry(target, (word,), category=row['kind']),)) for i,target in enumerate(row.get('glossary', ())))
    frames = ()
    if 'hud' in row:
        hud = row['hud']
        frames = (VisualTerm(hud['text'], hud['from_ms'], hud['until_ms'], hud['confidence'], row['kind']),)
    history = [HistoryHit(word, target, f'previous-{i}', '12', 'campaign')
               for i,target in enumerate(row.get('episode_votes', ()))]
    before = p.to_dict()
    graph = build_graph(p, visual=VisualGlossary(frames), visual_domain='source', memory=False, history=history,
                        glossary=GlossarySnapshot(glossaries), fallback_ids=[cue.id], listen_items=(),
                        calibration=calibration)
    if p.to_dict() != before:
        raise AssertionError('evidence collection changed project: ' + row['id'])
    offered = [card for card in graph.cards if card.after]
    if any((c.start,c.end) != (a,b) for c in offered):
        raise AssertionError('off-target proposal: '+row['id'])
    card = offered[0] if offered else None
    return dict(id=row['id'], source=word, candidate=card.after if card else None,
                raw=card.raw_score if card else None, confidence=card.confidence if card else None,
                high=bool(card and card.high_confidence), protected=bool(row.get('editor')),
                writable=bool(card and not card.protected and not card.review_only),
                conflict=bool(card and 'conflict' in card.reasons),
                reasons=list(card.reasons) if card else [])


def _named(split, calibration=None):
    observations = _read(split + '-observations.json')
    results = [_name_trial(row, calibration) for row in observations]
    labels = _read(split + '-answers.json')
    if {r['id'] for r in results} != labels.keys() or len(labels) != len(results):
        raise AssertionError('missing or duplicate labels')
    return [dict(r, truth=labels[r['id']]) for r in results]


def calibrate():
    """Fit without loading a single held-out answer."""
    data = _named('development')
    decisions = [(row['raw'], row['candidate']==row['truth'])
                 for row in data if row['candidate'] and not row['protected'] and not row['conflict']]
    return ConfidenceCalibration.fit(decisions), len(decisions)


def score_names(calibration, split='heldout'):
    data = _named(split, calibration)
    eligible = [row for row in data if not row['protected']]
    protected = [row for row in data if row['protected']]
    high = [row for row in eligible if row['high']]
    suggested = [row for row in eligible if row['writable'] and not row['conflict']]
    wrong = [row['id'] for row in eligible if row['source'] != row['truth']]
    def error_after(accepted):
        return [row['id'] for row in eligible if (row['candidate'] if row in accepted else row['source']) != row['truth']]
    def brier(field):
        accepted = [row for row in suggested if row['raw'] is not None]
        return sum((row[field] - int(row['candidate'] == row['truth']))**2 for row in accepted) / len(accepted)
    return dict(eligible=len(eligible), protected=len(protected),
                allowed_despite_protection=[r['id'] for r in protected if r['writable'] or r['high']],
                initial_errors=len(wrong), high=len(high), high_correct=sum(r['candidate']==r['truth'] for r in high),
                high_errors=[r['id'] for r in high if r['candidate'] != r['truth']],
                high_only_remaining=error_after(high), suggestions=len(suggested),
                all_uncontested_remaining=error_after(suggested),
                conflicts=[r['id'] for r in eligible if r['conflict']],
                brier_raw=brier('raw'), brier_calibrated=brier('confidence'))


@contextmanager
def _mode(enabled):
    previous = os.environ.get(FLAG)
    os.environ[FLAG] = '1' if enabled else '0'
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop(FLAG, None)
        else:
            os.environ[FLAG] = previous


def _wilson(k, n):
    z = 1.95996398454
    p = k/n
    radius = z * sqrt((p*(1-p)+z*z/(4*n))/n)
    return [(p+z*z/(2*n)+side*radius)/(1+z*z/n) for side in (-1,1)]


def score_voices(folder):
    """Replay speaker labels from a file first, then the same clips with cross-episode evidence."""
    profiles, queries, unknown = [np.load(FIXTURES / (name+'.npy'), allow_pickle=False)
                                  for name in ('profiles','voice-probes','strangers')]
    db = SpeakerVault(Path(folder) / 'controlled.sqlite3', model='fixture-32')
    for n, vector in enumerate(profiles):
        db.enroll(VoiceProfile(f'cast-{n}', f'角色 {n}', series='campaign'), [vector])
    inputs = _read('voice-observations.json')
    predictions, raw_auto, safe_auto = {}, Counter(), Counter()
    assigned = {'w11':{}, 'w16':{}}
    for i in range(0, len(inputs), 2):
        group = inputs[i:i+2]
        probes = {row['local_label']: queries[i+j] for j, row in enumerate(group)}
        with _mode(False):
            previous = db.identify_vectors(probes, series='campaign')
        with _mode(True):
            current = db.identify_vectors(probes, series='campaign')
        speech = [SubtitleCue(j+1, row['interval'][0]/1000., row['interval'][1]/1000., row['text'],
                              speaker=row['local_label']) for j, row in enumerate(group)]
        project = project_from_runtime_cues(FIXTURES/f'voices-{i}.synthetic.mkv', speech, initialize_layout=False)
        project.media.duration_ms = 3_000
        project.studio_state['series_binding'] = {'series_id':'campaign'}
        graph = build_graph(project, matches=current, memory=False, glossary=GlossarySnapshot(), listen_items=())
        for j, row in enumerate(group):
            card, = graph.for_cue(str(j+1))
            assert card.overlap and card.overlap[-1] != row['local_label']
            legacy = previous[row['local_label']]
            prior = row['prior_key']
            old = legacy.profile.key if legacy.status == 'auto' else prior
            new = card.voice.key if card.voice.status == 'auto' else prior
            raw_auto[legacy.status] += 1
            safe_auto[card.voice.status] += 1
            predictions[row['id']] = (prior, old, new)
            if legacy.status == 'auto':
                assigned['w11'][row['id']] = old
            if card.voice.status == 'auto':
                assigned['w16'][row['id']] = new
    # Only now reveal the identity of the speakers.
    labels = _read('voice-answers.json')
    assert labels.keys() == predictions.keys() and len(labels) == len(inputs)
    errors = [sum(answer[i] != labels[key] for key, answer in predictions.items()) for i in range(3)]
    automatic_errors = {mode: sum(labels[k] != named for k,named in table.items()) for mode,table in assigned.items()}
    confirmation = np.load(FIXTURES / 'confirmation' / 'strangers.npy', allow_pickle=False)
    difficult = np.load(FIXTURES / 'confirmation' / 'near-neighbours.npy', allow_pickle=False)
    with _mode(True):
        results = [db.match(vector, series='campaign') for vector in unknown]
        new_results = [db.match(vector, series='campaign') for vector in confirmation]
        hard = Counter(db.match(vector, series='campaign').status for vector in difficult)
    new_fps = [i for i, result in enumerate(new_results) if result.status == 'auto']
    false_ids = [i for i, r in enumerate(results) if r.status == 'auto']
    return dict(speakers=len(labels), local_id_errors=errors[0], w11_errors=errors[1], decision_errors=errors[2],
                w11=raw_auto, w16=safe_auto, auto_errors=automatic_errors, strangers=len(unknown), false_ids=false_ids,
                hard=dict(n=len(difficult), counts=hard, wilson95=_wilson(hard['auto'],len(difficult))),
                unknown_status=Counter(r.status for r in results), wilson95=_wilson(len(false_ids), len(unknown)),
                verification=dict(n=len(new_results), false_ids=new_fps,
                                  counts=Counter(r.status for r in new_results),
                                  wilson95=_wilson(len(new_fps), len(new_results))))


def replay_audio():
    real = audition(FIXTURES/'overlap-w11')
    mix, english, chinese = np.load(real.path, allow_pickle=False)
    assert real.speakers == ('B','A') and (real.start_ms, real.end_ms, real.rate) == (6000,9000,16000)
    results = {}
    for label, name, stem in [('A','zh',chinese), ('B','en',english)]:
        with wave.open(str(ROOT / 'assets' / 'diagnostics' / f'speech_{name}.wav'), 'rb') as sound:
            assert (sound.getnchannels(), sound.getframerate(), sound.getsampwidth()) == (1,16000,2)
            reference = np.frombuffer(sound.readframes(48000), dtype='<i2').astype('float32') / 32768
        gate = assess_separation(mix, stem, 16000, reference=reference)
        blind = real.quality[label]
        results[label] = dict(mix=gate.mixture.correlation, stem=gate.separated.correlation,
                              mix_si_snr=gate.mixture.snr_db, stem_si_snr=gate.separated.snr_db,
                              reference=gate.accepted, blind=blind.accepted, blind_reasons=list(blind.reasons))
    controls = _read('ecapa-replay.json')
    trials = [(t['trial'], t['query'], voice_decision(t['score'], t['runner_up'])) for t in controls['trials']]
    return dict(separation=results, ecapa_cosine_replay=trials)


def replay_ocr():
    data = _read('winrt-result.json')['glossary']
    frames = tuple(VisualTerm(**term) for term in data['terms'])
    project = project_from_runtime_cues(FIXTURES/'clip.mp4', [
        SubtitleCue(1, .44, .87, '拿到月影箭了', speaker='A'),
        SubtitleCue(2, 1., 1.82, '下一站白雪岗', speaker='A'),
        SubtitleCue(3, 2., 2.94, '月影箭和白雪岗', speaker='A')], initialize_layout=False)
    project.media.duration_ms = 3000
    graph = build_graph(project, glossary=GlossarySnapshot(), memory=False, visual=VisualGlossary(frames),
                        visual_domain='source', listen_items=())
    return [(card.cue_id, card.before, card.after, card.frames[0].at_ms) for card in graph.cards]


def score_recut(folder):
    """Replay the shipping command objects with dict labels hidden from the commands themselves."""
    from copy import deepcopy
    from unittest.mock import patch
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import (
        StudioCue, StudioSpeaker, StudioMedia, SubtitleProject, load_project, save_project,
    )
    from twobyteasr.subtitle_rules import subtitle_translation as translation
    from twobyteasr.timeline.clip_speed import clip_speed_command
    from twobyteasr.timeline.semantic_provenance import SourceIndex
    from twobyteasr.timeline.studio_caption_timeline import KEY
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand, SetCueTranslationCommand
    from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, sequence_of
    from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command

    app = QApplication.instance() or QApplication([])
    data = _read('recut.json')
    source = {row[0]: row for row in data['source']}
    p = SubtitleProject(StudioMedia('offline-recut.mkv', duration_ms=data['timeline_ms']),
                        speakers=[StudioSpeaker(k,k) for k in data['speakers']])
    directory = {}
    approved = {}
    for key, at, text, speaker, translated in data['source']:
        cue = StudioCue(key, at, at+700, text, speaker, original_text=text, evidence_refs=[key])
        cue.appearance_override = {'color':'#ACFAE5'}
        cue.transform = {'caption_keys': {'x': [[0,0,'linear'],[147,1,'linear'],[700,0,'linear']]}}
        words = [dict(text=part, char_start=x, char_end=y, start_ms=a, end_ms=b, evidence_ref=key)
                 for part, x,y,a,b in [(text[:1], 0,1,at,at+200),(text[1:],1,len(text),at+200,at+700)]]
        p.cues.append(cue)
        p.asr_evidence[key] = dict(text=text, speaker_id=speaker, start_ms=at, end_ms=at+700, words=deepcopy(words))
        directory[key] = dict(source_cue_id=key, source_start_ms=at, source_end_ms=at+700,
                              source_path=p.media.path, evidence_refs=[key], text=text,
                              word_alignment='exact_token_text', words=words)
        approved[key] = text
    p.validate()
    p.video_tracks[0].locked = sequence_of(p).video_track_locked = False
    p.render_settings['_cue_domain'] = 'timeline'
    p.studio_state.update({KEY: dict(version=1, instances=directory)}, manual_caption_text=approved,
                          glossary_proofread_decisions={'answer1':[dict(term='月影剑',decision='approved')]})
    for key,*_,translated in data['source']:
        translation.set_manual(p,key,translated)
    original = deepcopy(p.asr_evidence)
    expected_versions = {}
    counters = Counter()

    def snapshot():
        records = translation.read_records(p)
        # The paint invalidation generation advances on undo too. Compare every
        # authored field, including the actual effects, marks and keyframes.
        rows = [{k:v for k,v in vars(cue).items() if k != 'appearance_generation'} for cue in p.cues]
        return deepcopy((rows, records, p.studio_state[KEY], p.studio_state.get('manual_caption_text'),
                         p.studio_state.get('glossary_proofread_decisions'), p.asr_evidence,
                         [s.to_dict() for s in sequence_of(p).segments]))

    def step(command):
        old = snapshot()
        stack.push(command)
        new = snapshot()
        stack.undo()
        assert snapshot() == old
        stack.redo()
        assert snapshot() == new
        counters['undo_redo'] += 1

    def check(rows, segments=None):
        index = SourceIndex(p)
        records = translation.read_records(p)
        assert len(p.cues) == len(rows) and original == p.asr_evidence
        for c, key in zip(p.cues, rows):
            _, at, body, who, translated = source[key]
            use = index.placement(c.start_ms, c.end_ms)
            slot = segments.get(use.instance_id) if segments else None
            if slot in expected_versions:
                body, translated = expected_versions[slot]
            proof = index.receipts[c.id]
            span = index.span_for(c)
            assert (span.start_ms, span.end_ms) == (at, at+700)
            assert c.evidence_refs == [key] and c.text == body and c.speaker_id == who
            assert p.studio_state['manual_caption_text'][c.id] == body
            assert records[c.id]['text'] == translated
            if not translated:
                assert records[c.id]['cleared']
            assert c.appearance_override['color'] == '#ACFAE5'
            assert c.transform['caption_keys']['x'][1][0] == 147
            assert [word['start_ms']-c.start_ms for word in proof['words']] == [0,200]
            assert not proof.get('needs_review')
            if key == 'answer1':
                assert p.studio_state['glossary_proofread_decisions'][c.id][0]['term'] == '月影剑'
                counters['term_confirmations'] += 1
            counters['retained'] += 1

    with patch.object(translation, '_call_provider', side_effect=AssertionError('paid replay')) as paid, \
         patch.object(translation, 'translate', side_effect=AssertionError('translation scheduled')) as work:
        stack = QUndoStack()
        step(clip_speed_command(p, 'V1', p.video_tracks[0].clips[0].id, 1.7))
        for i, edit in enumerate(data['edits']):
            wanted = [HighlightCandidate(k, k, *data['cuts'][k], status='accepted') for k in edit['order']]
            step(generate_edit_command(p, wanted))
            segments = dict(zip((s.id for s in sequence_of(p).segments),edit['order'],strict=True))
            if edit['id'] == 'three-uses':
                expected_versions.update(data['instance_changes'])
                for cue in list(p.cues):
                    key = segments[SourceIndex(p).placement(cue.start_ms, cue.end_ms).instance_id]
                    if key in expected_versions:
                        text, translation_text = expected_versions[key]
                        step(SetCueFieldsCommand(p, cue.id, {'text':text}, '人工校对'))
                        step(SetCueTranslationCommand(p, cue.id, translation_text))
            stack.clear()
            p = load_project(save_project(p, Path(folder) / f'cut-{i}.2byteproj'))
            counters['reopened'] += 1
            check(edit['expected'],segments)
        step(restore_full_sequence_command(p))
        check(list(source))
        counters.update(paid=paid.call_count, translation_requests=work.call_count)
        stack.clear()
        app.processEvents()
    return dict(counters)


def score():
    verify_inputs()
    calibration, n = calibrate()
    with TemporaryDirectory(prefix='w16-vault-') as d:
        return dict(manifest=MANIFEST, calibration=asdict(calibration), development=n, names=score_names(calibration),
                    confirmation=score_names(calibration,'confirmation/secondary'),
                    voices=score_voices(d), audio=replay_audio(), ocr=replay_ocr(), recut=score_recut(d))


if __name__ == '__main__':
    print(json.dumps(score(), ensure_ascii=False, indent=2))
