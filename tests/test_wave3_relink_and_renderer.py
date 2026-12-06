"""Regression coverage for replacing a recording and exporting plain subtitles."""
import copy
import os
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style.style_recipe import route_recipe
from twobyteasr.exports.export_timeline import write_export_ass
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
from twobyteasr.exports.video_export import capture_video_graph
from twobyteasr.playback.playback_plan import playback_plan
from twobyteasr.playback.waveform_cache import WaveformCache, generate_waveform_cache
from twobyteasr.projects.studio_project import StudioMedia, StudioCue, SubtitleProject, hydrate_media_contract
from twobyteasr.rendering.advanced_renderer import project_requires_advanced
from twobyteasr.rendering import renderer_environment as env
from twobyteasr.studio.studio_helpers import probe_media_identity
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.timeline.studio_edit_sequence import sequence_of, timeline_duration_ms
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import relink_media_asset


def media_pair(folder):
    files = []
    for name, seconds, tone, color in [('video', 1, 330, 'blue'), ('video_1', 2, 880, 'red')]:
        path = folder / (name + '.mp4')
        subprocess.run([str(ffmpeg_tool()), '-loglevel', 'error', '-y', '-f', 'lavfi', '-i',
                        f'color={color}:s=320x180:r=25:d={seconds}', '-f', 'lavfi', '-i',
                        f'sine=frequency={tone}:sample_rate=48000:duration={seconds}',
                        '-threads', '2', '-c:v', 'libx264', '-c:a', 'aac', str(path)], check=True, timeout=20)
        files.append(path)
    return files


def project_for(path):
    p = SubtitleProject(media=StudioMedia(str(path), duration_ms=1000, width=320, height=180),
                        cues=[StudioCue('text', 0, 800, '基础字幕')])
    p.validate()
    hydrate_media_contract(p, probe_media_identity(path))
    return p


def test_relink_real_export_and_one_step_undo(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    short, long = media_pair(tmp_path)
    p = project_for(short)
    # Exercise a project saved with a different Windows path spelling.
    p.media.path = str(short).replace('\\', '/')
    before = copy.deepcopy((p.media, p.media_pool, p.video_tracks, p.audio_tracks,
                            sequence_of(p), p.studio_state))
    p.style_recipes[p.cues[0].style_id] = {'name':'Basic','engine':'native','typography':{'fontSize':32,'bold':True},
        'colors':{'fill':'#FFEEEEEE'}, 'outline':{'width':1,'shadow':1}}
    assert not project_requires_advanced(p)
    from twobyteasr.rendering.advanced_renderer import AdvancedRendererBackend
    monkeypatch.setattr(AdvancedRendererBackend, 'status', lambda *_: pytest.fail('unexpected Remotion lookup'))
    stack = QUndoStack()
    identity = probe_media_identity(long)
    stack.push(media_graph_command(p, 'relink', lambda w: relink_media_asset(
        w, p.media_pool[0].asset_id, long, fingerprint=identity['fingerprint'], identity=identity)))
    assert timeline_duration_ms(p) == p.media.duration_ms == sequence_of(p).source_duration_ms == 2000
    assert p.studio_state['media_time_mapping']['duration_ms'] == 2000
    assert p.media_pool[0].audio_metadata['streams'][0]['duration_ms'] >= 1950
    for c in [p.video_tracks[0].clips[0], p.audio_tracks[0].clips[0], sequence_of(p).segments[0]]:
        assert (c.source_in_ms, c.source_out_ms, c.timeline_out_ms) == (0, 2000, 2000)
    assert Path(playback_plan(p).audio_at(1450)[0]['source_path']) == long
    ffmpeg = ffmpeg_tool()
    old_wave, new_wave = [WaveformCache(generate_waveform_cache(path, ffmpeg, cache_root=tmp_path/'wave'))
                          for path in (short, long)]
    assert old_wave.root != new_wave.root and Path(new_wave.metadata.source_path) == long
    assert abs(new_wave.metadata.duration_ms - 2000) < 50
    ass = tmp_path / 'native.ass'
    write_export_ass(p, ass)
    assert r'\xshad1\yshad1' in ass.read_text(encoding='utf-8-sig')
    graph = capture_video_graph(p)
    job = RenderJob(p.media.path, str(ass), str(tmp_path/'export.mp4'),
                    RenderSettings(encoder='libx264', preset='ultrafast', width=320, height=180,
                                   fps=25, audio_codec='aac'), duration_seconds=graph['duration_ms']/1000,
                    video_graph=graph)
    output = run_render_job(ffmpeg, job)
    assert abs(probe_media_identity(output)['duration_ms'] - 2000) < 60
    data = subprocess.check_output([str(ffmpeg), '-v','error','-ss','1.1','-i',str(output),'-t','0.5',
                                    '-vn','-ac','1','-ar','48000','-f','f32le','-'], timeout=12)
    pcm = np.frombuffer(data, dtype='<f4')
    assert abs(np.argmax(abs(np.fft.rfft(pcm))) * 48000 / len(pcm) - 880) < 5
    stack.undo()
    assert (p.media, p.media_pool, p.video_tracks, p.audio_tracks, sequence_of(p), p.studio_state) == before
    assert Path(playback_plan(p).audio_at(500)[0]['source_path']) == short
    stack.redo()
    assert sequence_of(p).segments[0].timeline_out_ms == 2000


@pytest.mark.parametrize('shadow', [0, 1, {'strength':2,'opacity':1,'blur':0,'spread':0}])
def test_native_controls_and_advanced_effects(shadow):
    p = SubtitleProject(media=StudioMedia('video.mp4'), cues=[StudioCue('a',0,800,'字幕')])
    assert not project_requires_advanced(p)
    recipe = {'name':'基本','engine':'native','typography':{'fontFamily':'Arial','fontSize':62},
              'layout':{'alignment':7,'positionX':100},'colors':{'fill':'#FF88AABB'},
              'outline':{'width':2,'shadow':shadow}}
    p.style_recipes[p.cues[0].style_id] = recipe
    assert not project_requires_advanced(p)
    for patch in [{'effects':{'glow':8}}, {'outline':{'shadow':{'blur':4,'opacity':.6}}},
                  {'outline':{'layers':[{'width':2},{'width':4}]}}]:
        assert route_recipe({**recipe, **patch}).engine == 'remotion'


def test_frozen_layout_reuses_lock_across_daily_roots(tmp_path, monkeypatch):
    import sys
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.delenv('2BYTEASR_INSTALL_ROOT', raising=False)
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(tmp_path/'profile'))
    roots = []
    for day in ('first','second'):
        install = tmp_path / day
        monkeypatch.setattr(sys, 'executable', str(install/'studio.exe'))
        (install/'_internal/renderer').mkdir(parents=True)
        source = install/'renderer'
        source.mkdir()
        (source/'package-lock.json').write_text('{}')
        (source/'service.mjs').write_text(day)
        assert env.shipped_renderer() == source
        deps = env._cache_dir(source)/'dependencies'
        if not roots:
            for name in ('remotion','@remotion/renderer','@remotion/bundler','@remotion/cli','gsap'):
                package = deps/'node_modules'/name
                package.mkdir(parents=True)
                (package/'package.json').write_text('{}')
            cli = env.cli_path(deps)
            cli.parent.mkdir()
            cli.touch()
        actual = env.renderer_root()
        assert (actual/'service.mjs').read_text() == day
        assert os.path.samefile(actual/'node_modules', deps/'node_modules')
        roots.append(actual)
    assert roots[0] != roots[1] and roots[0].parent == roots[1].parent

def test_short_replacement_clamps_cut_and_restores_stream_lanes(tmp_path):
    from twobyteasr.projects.studio_project import stream_lane_tracks
    from twobyteasr.projects.project_range import validated_range
    short, long = media_pair(tmp_path)
    p = project_for(long)
    info = probe_media_identity(long)
    stream = dict(info["audio_streams"][0], ordinal=1, stream_index=2, is_default=False)
    hydrate_media_contract(p, {**info, "audio_streams": [*info["audio_streams"], stream]})
    seq = sequence_of(p)
    seq.out_point_ms = 2000
    original = copy.deepcopy((p.video_tracks, p.audio_tracks, p.av_track_groups, seq))
    stack = QUndoStack()
    stack.push(media_graph_command(p, 'replace', lambda w: relink_media_asset(
        w, p.media_pool[0].asset_id, short, identity=probe_media_identity(short))))
    assert validated_range(p) == (0, 1000)
    assert all(c.source_out_ms <= 1000 for t in (*p.video_tracks,*p.audio_tracks) for c in t.clips)
    assert not any(t.clips for t in stream_lane_tracks(p))
    stack.undo()
    assert (p.video_tracks, p.audio_tracks, p.av_track_groups, sequence_of(p)) == original


def test_installer_uses_bundled_npm_verifies_status_and_reuses(tmp_path, monkeypatch):
    from twobyteasr.rendering.advanced_renderer import AdvancedRendererBackend
    install = tmp_path / "program"
    monkeypatch.setenv("2BYTEASR_INSTALL_ROOT", str(install))
    monkeypatch.setenv("2BYTEASR_USER_DATA_ROOT", str(tmp_path / "profile"))
    source = install / "renderer"
    source.mkdir(parents=True)
    for name in ("package.json", "package-lock.json", "process_policy.cjs", "export_bootstrap.cjs"):
        (source/name).write_text("{}")
    node = install / "tools/node" / ("node.exe" if os.name == "nt" else "node")
    npm = node.parent / "node_modules/npm/bin/npm-cli.js"
    npm.parent.mkdir(parents=True)
    npm.touch()
    node.write_bytes(bytes(2048))
    browser = tmp_path / "chrome"
    browser.touch()
    monkeypatch.setenv("TWOBYTEASR_RENDERER_CHROME", str(browser))
    calls = []
    def populate(command, *, cwd, **kwargs):
        assert command[:3] == [str(node), str(npm), "ci"]
        calls.append(cwd)
        for name in ("remotion", "@remotion/renderer", "@remotion/bundler", "@remotion/cli", "gsap"):
            package = cwd / "node_modules" / name
            package.mkdir(parents=True)
            (package/"package.json").write_text("{}")
        cli = env.cli_path(cwd)
        cli.parent.mkdir()
        cli.touch()
        return subprocess.CompletedProcess(command, 0, "", "")
    import platform
    platform.machine()  # Resolve the platform before intercepting npm.
    monkeypatch.setattr(subprocess, "run", populate)
    assert not AdvancedRendererBackend().status().available
    target = env.install_renderer()
    assert AdvancedRendererBackend().status().available
    assert env.install_renderer() == target and len(calls) == 1
