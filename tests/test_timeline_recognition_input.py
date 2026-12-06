import copy
import hashlib
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.recognition.recognition_input import (capture_recognition_snapshot,
    prepare_recognition_input, attach_timeline_result)
from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue
from twobyteasr.timeline.studio_edit_sequence import (EditSequence, VideoSegment,
    store_sequence, projected_cues, timeline_duration_ms)
from twobyteasr.timeline.studio_media_pool import sync_primary_video_track_from_sequence


@pytest.fixture
def project(tmp_path):
    source = tmp_path / "source.wav"
    rate = 16000
    pcm = np.concatenate([.15*np.sin(2*np.pi*(200+50*i)*np.arange(rate)/rate)
                          for i in range(25)])
    with wave.open(str(source), "wb") as out:
        out.setparams((1,2,rate,0,"NONE","not compressed"))
        out.writeframes((pcm*32767).astype("<i2").tobytes())
    p = SubtitleProject(media=StudioMedia(path=str(source),duration_ms=25000,width=160,height=90))
    p.validate()
    p.cues = [StudioCue("original",21000,22000,"原稿")]
    seq = EditSequence(source_path=str(source),source_duration_ms=25000,video_track_locked=False,
        segments=[VideoSegment(f"cut{i}",str(source),a,a+1000,i*1000,(i+1)*1000)
                  for i,a in enumerate((2000,10000,20000))])
    store_sequence(p,seq)
    sync_primary_video_track_from_sequence(p,seq)
    return p


def test_noncontiguous_audio_and_all_branches_identity(project,tmp_path):
    snapshot = capture_recognition_snapshot(project)
    assert snapshot["duration_ms"] == 3000
    assert [s["source_in_ms"] for s in snapshot["audio_graph"]["segments"]] == [2000,10000,20000]
    ffmpeg = Path(__file__).resolve().parents[1]/"tools/ffmpeg/bin/ffmpeg.exe"
    path = prepare_recognition_input(snapshot,tmp_path,ffmpeg)
    with wave.open(path,"rb") as wav:
        actual = np.frombuffer(wav.readframes(wav.getnframes()),dtype="<i2")
        assert wav.getnframes() == 48000
    with wave.open(project.media.path,"rb") as wav:
        original = np.frombuffer(wav.readframes(wav.getnframes()),dtype="<i2")
    expected = np.concatenate([original[a*16:(a+1000)*16] for a in (2000,10000,20000)])
    # Export mix resamples via 48k. Boundary filter ringing is expected;
    # correlation and interior amplitude verify source content and no doubling.
    for i in range(3):
        a,b = actual[i*16000+100:(i+1)*16000-100], expected[i*16000+100:(i+1)*16000-100]
        assert np.corrcoef(a,b)[0,1] > .999
        assert abs(np.std(a)/np.std(b)-1) < .002
    assert prepare_recognition_input(snapshot,tmp_path,ffmpeg) == path


def test_studio_preflight_adopts_a_finishing_flv_once_without_changing_the_snapshot(tmp_path):
    from twobyteasr.recognition.recognition_input import identify_timeline_source
    from twobyteasr.recognition.recognition_result import source_stat
    from twobyteasr.recognition.service import CancellationToken

    source = tmp_path / "recording.flv"
    source.write_bytes(b"initial audio")
    captured = source_stat(source.stat())

    class AppendDuringHash(CancellationToken):
        checks = 0

        def raise_if_cancelled(self):
            self.checks += 1
            if self.checks == 2:
                with source.open("ab") as stream:
                    stream.write(b"final packets")
            super().raise_if_cancelled()

    context = SimpleNamespace(cancellation_token=AppendDuringHash(), media_identities={})
    events = []
    result = identify_timeline_source(str(source), captured, context,
                                     report=lambda event, **fields: events.append(event))
    assert result["size"] > captured["size"]
    assert result["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert events == ["timeline_source_retry", "timeline_source_grown"]


def test_timeline_input_rejects_truncated_second_clip_even_when_mix_has_full_length(project, tmp_path):
    from twobyteasr.recognition.recognition_input import TimelineInputError

    snapshot = capture_recognition_snapshot(project)
    snapshot["audio_graph"]["segments"][1]["source_in_ms"] = 24900
    ffmpeg = Path(__file__).resolve().parents[1] / "tools/ffmpeg/bin/ffmpeg.exe"
    with pytest.raises(TimelineInputError, match="片段音频未完整解码") as info:
        prepare_recognition_input(snapshot, tmp_path, ffmpeg)
    assert info.value.diagnostics["layer_index"] == 1
    assert not list(tmp_path.rglob("timeline.wav"))
    assert not list(tmp_path.rglob("timeline-*.wav"))


def test_continuously_growing_file_reaches_fourth_attempt_without_following_eof(tmp_path):
    from twobyteasr.recognition.recognition_input import TimelineInputError, identify_timeline_source
    from twobyteasr.recognition.recognition_result import source_stat
    from twobyteasr.recognition.service import CancellationToken

    path = tmp_path / "recording.flv"
    path.write_bytes(b"initial")
    captured = source_stat(path.stat())

    class KeepRecording(CancellationToken):
        checks = 0

        def raise_if_cancelled(self):
            self.checks += 1
            assert self.checks <= 8, "Each short hash attempt should read the original length once."
            with path.open("ab") as stream:
                stream.write(b"more packets")
            super().raise_if_cancelled()

        def wait(self, timeout):
            pass

    context = SimpleNamespace(cancellation_token=KeepRecording(), media_identities={})
    events = []
    with pytest.raises(TimelineInputError, match="FLV 素材仍在寫入") as error:
        identify_timeline_source(str(path), captured, context, report=lambda event, **data: events.append(event))
    assert error.value.diagnostics["attempts"] == 4
    assert events == ["timeline_source_retry"] * 3


def test_fingerprint_changes_for_reorder_repeat_rate_mute_gain(project):
    original = capture_recognition_snapshot(project)["fingerprint"]
    for mutate in (
        lambda p: setattr(p.video_tracks[0].clips[0],"source_in_ms",3000),
        lambda p: setattr(p.video_tracks[0].clips[0],"playback_rate",2.),
        lambda p: setattr(p.audio_tracks[0],"muted",True),
        lambda p: p.studio_state.update(audio_track_gain_db={"A1":-6}),
    ):
        other = copy.deepcopy(project)
        mutate(other)
        assert capture_recognition_snapshot(other)["fingerprint"] != original
    project.video_tracks[0].locked = True
    assert capture_recognition_snapshot(project)["audio_graph"]["segments"]


def test_result_is_timeline_local_and_does_not_overwrite_full(project):
    snapshot = capture_recognition_snapshot(project)
    recognized = SubtitleProject(media=StudioMedia(path=""),cues=[StudioCue("result",2100,2900,"最后一段")])
    result = attach_timeline_result(recognized,snapshot)
    assert result.project_id != project.project_id
    assert project.cues[0].text == "原稿"
    assert [(c.start_ms,c.end_ms) for c in projected_cues(result)] == [(2100,2900)]
    assert [(c.start_ms,c.end_ms) for c in projected_cues(result,domain="source")] == [(20100,20900)]
    reloaded = SubtitleProject.from_dict(result.to_dict())
    assert projected_cues(reloaded)[0].text == "最后一段"
    assert timeline_duration_ms(reloaded) == 3000
    # A cue crossing an edit boundary must not duplicate its full sentence.
    result.cues.append(StudioCue("boundary",900,1100,"跨切点回应"))
    assert len(projected_cues(result)) == 2


def test_new_recognition_does_not_inherit_old_host_or_hidden_anonymous_id(project):
    from twobyteasr.projects.studio_project import StudioSpeaker
    project.speakers=[StudioSpeaker('NEMO_01',is_host=True),StudioSpeaker('OLD')]
    project.studio_state.update(speaker_track_order=['OLD','NEMO_01'],
                               subtitle_track_visibility={'NEMO_01':False},last_selected_cue='old-cue')
    snapshot=capture_recognition_snapshot(project)
    recognized=SubtitleProject(media=StudioMedia(path=''),speakers=[StudioSpeaker('NEMO_01')],
        cues=[StudioCue('new',0,1000,'新说话人','NEMO_01')])
    result=attach_timeline_result(recognized,snapshot)
    assert [s.id for s in result.speakers]==['NEMO_01']
    assert not result.speakers[0].is_host
    assert result.studio_state['speaker_track_order']==['NEMO_01']
    assert not result.studio_state['subtitle_track_visibility']
    assert 'last_selected_cue' not in result.studio_state
    assert result.generation_metadata['timeline_recognition']['original_speakers'][0]['is_host']
    assert project.speakers[0].is_host  # Source and restoration evidence stay intact.


def test_restore_original_and_undo_keep_both_domains(project):
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QUndoStack
    from twobyteasr.timeline.studio_edit_commands import restore_full_sequence_command
    app = QApplication.instance() or QApplication([])
    snapshot = capture_recognition_snapshot(project)
    recognized = SubtitleProject(media=StudioMedia(path=""),cues=[StudioCue("original",2100,2900,"改稿")])
    result = attach_timeline_result(recognized,snapshot)
    stack = QUndoStack()
    stack.push(restore_full_sequence_command(result))
    assert "timeline_recognition" not in result.generation_metadata
    assert [(c.text,c.start_ms) for c in projected_cues(result)] == [("原稿",21000)]
    stack.undo()
    assert [(c.text,c.start_ms) for c in projected_cues(result)] == [("改稿",2100)]


def test_rate_and_gap_are_preserved(project,tmp_path):
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    seq = copy.deepcopy(sequence_of(project))
    seq.segments = [VideoSegment("cut0",project.media.path,2000,4000,1000,2000),
                    VideoSegment("repeat",project.media.path,2000,4000,3000,5000)]
    store_sequence(project,seq)
    sync_primary_video_track_from_sequence(project,seq)
    snapshot = capture_recognition_snapshot(project)
    assert snapshot["duration_ms"] == 5000
    assert [s["playback_rate"] for s in snapshot["audio_graph"]["segments"]] == [2.,1.]
    ffmpeg = Path(__file__).resolve().parents[1]/"tools/ffmpeg/bin/ffmpeg.exe"
    path = prepare_recognition_input(snapshot,tmp_path,ffmpeg)
    with wave.open(path,"rb") as wav:
        pcm = np.frombuffer(wav.readframes(wav.getnframes()),dtype="<i2")
    assert len(pcm) == 80000
    assert not np.any(pcm[:15900]) and not np.any(pcm[32100:47900])
    assert np.max(np.abs(pcm[16000:32000])) > 1000



def test_full_replacement_never_binds_previous_german_translation_to_new_english_id(project,tmp_path):
    from twobyteasr.subtitle_rules import subtitle_translation as tr
    from twobyteasr.projects.studio_project import save_project,load_project
    project.cues[0].text='Deutscher alter Text'
    project.generation_metadata['language']={'requested':'auto','code':'de'}
    tr.set_manual(project,project.cues[0].id,'旧德语人工译文',target='zh-Hans')
    before=copy.deepcopy(project.to_dict());snapshot=capture_recognition_snapshot(project)
    incoming=SubtitleProject(StudioMedia(''),cues=[StudioCue('original',100,1900,'New English source')],
        generation_metadata={'language':{'requested':'en','code':'en','mode':'manual'}})
    result=attach_timeline_result(incoming,snapshot)
    assert not result.generation_metadata.get('translations') and not result.generation_metadata.get('translation_records')
    assert not tr.translation_view(result)['original']['text']
    assert result.generation_metadata['timeline_recognition']['original_caption_metadata']['translations']['original']=='旧德语人工译文'
    assert project.to_dict()==before
    reopened=load_project(save_project(result,tmp_path/'new-English.2byteproj'))
    assert not tr.translation_view(reopened)['original']['text'] and reopened.cues[0].text=='New English source'


def test_full_replacement_fresh_translation_and_restore_undo_keep_their_own_source(project):
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QUndoStack
    from twobyteasr.timeline.studio_edit_commands import restore_full_sequence_command
    from twobyteasr.subtitle_rules import subtitle_translation as tr
    app=QApplication.instance() or QApplication([])
    project.cues[0].text='Alter deutscher Text'
    project.generation_metadata['language']={'requested':'de','code':'de'}
    project.asr_evidence={'old-evidence':{'source':'original-model'}}
    tr.set_manual(project,'original','旧译文',target='zh-Hans')
    snapshot=capture_recognition_snapshot(project)
    incoming=SubtitleProject(StudioMedia(''),cues=[StudioCue('original',100,1900,'New English source')],
        generation_metadata={'language':{'requested':'en','code':'en'}})
    incoming.asr_evidence={'new-evidence':{'source':'new-model'}}
    tr.set_manual(incoming,'original','新英语译文',target='zh-Hans')
    result=attach_timeline_result(incoming,snapshot)
    assert tr.translation_view(result)['original']['text']=='新英语译文'
    stack=QUndoStack();stack.push(restore_full_sequence_command(result))
    assert result.generation_metadata['language']['code']=='de'
    assert tr.translation_view(result)['original']['text']=='旧译文' and 'old-evidence' in result.asr_evidence
    stack.undo()
    assert result.generation_metadata['language']['code']=='en'
    assert tr.translation_view(result)['original']['text']=='新英语译文' and 'new-evidence' in result.asr_evidence
    stack.redo()
    assert tr.translation_view(result)['original']['text']=='旧译文'


def test_audio_mix_accepts_a_plain_job_without_export_context():
    # 2026-12-04: recognition, cue preview, loudness, the live meter and vocal
    # separation build the mix from a start/duration job, not an export job.
    from twobyteasr.exports.audio_export import compile_audio_mix
    layer = dict(source_path='a.wav', timeline_in_ms=0, timeline_out_ms=1000, source_in_ms=500,
                 playback_rate=1., gain_db=0.)
    job = SimpleNamespace(start_seconds=0., duration_seconds=1., video_graph=None)
    inputs, filters, label = compile_audio_mix('ffmpeg', job, [layer], audio_only=True, audio_verified=True)
    assert label == '[audio]' and inputs[-1] == 'a.wav' and len(filters) == 2
