"""Generate an isolated three-track fixture and audit source or --exe PATH."""
from pathlib import Path
import argparse
import json
import os
import sys
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--exe', type=Path)
    parser.add_argument('--scenario', choices=('feedback', 'studio-polish', 'live-edit', 'web-clock', 'providers'), default='feedback')
    parser.add_argument('--theme', type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    output = root/'tmp/theme-track-playback'/('frozen-' if args.exe else 'headed-')/time.strftime('%Y%m%d-%H%M%S')
    output.mkdir(parents=True)
    real_local=os.environ.get('LOCALAPPDATA','')
    os.environ['TWOBYTEASR_ACCEPTANCE_REAL_LOCALAPPDATA']=real_local
    codex=Path(real_local)/'Programs/OpenAI/Codex/bin/codex.exe'
    if codex.is_file():os.environ['TWOBYTEASR_CODEX_EXECUTABLE']=str(codex)
    os.environ.update(LOCALAPPDATA=str(output/'local'), APPDATA=str(output/'roaming'),
        QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1', DASHSCOPE_API_KEY='sk-local-test-dummy')
    from twobyteasr.processes import run_hidden_subprocess
    ffmpeg = root/'tools/ffmpeg/bin/ffmpeg.exe'
    sources = []
    for i, size in enumerate(('1920x1080', '640x480', '640x360')):
        source = output/f'tone-{i}.mp4'
        run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i',
            (f'color=c=0x30404a:size={size}:rate=60:duration=6' if args.scenario in ('studio-polish','live-edit') and i == 0
             else f'testsrc2=size={size}:rate=60:duration=6'), '-f', 'lavfi', '-i',
            f'sine=frequency={440+i*330}:sample_rate=48000:duration=6',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '23', '-c:a', 'aac', str(source)],
            purpose='isolated feedback audit fixture', check=True, timeout=60)
        sources.append(source)
    from twobyteasr.studio_project import SubtitleProject, StudioMedia, StudioCue, VideoTransform, save_project
    from twobyteasr.studio_media_pool import add_media_asset, create_video_track, add_video_clip, set_audio_master_mode
    project = SubtitleProject(media=StudioMedia(path=str(sources[0]), duration_ms=6000, width=1920, height=1080),
        cues=[StudioCue('cue', 0, 6000, '逐轨音量 · 首尾完整性验证')])
    project.validate()
    if args.theme:
        from twobyteasr.web_theme import import_theme_archive
        from twobyteasr.style_recipe import StyleRecipe
        project.style_recipes[project.cues[0].style_id] = StyleRecipe(
            name='Clock acceptance',engine='remotion',web_theme=import_theme_archive(args.theme)).to_dict()
    for i in (1, 2):
        asset = add_media_asset(project, sources[i], duration_ms=6000,
            video_metadata={'has_video': True, 'width': 640, 'height': 480 if i == 1 else 360, 'fps': 60},
            audio_metadata={'has_audio': True})
        track = create_video_track(project)
        clip = add_video_clip(project, track.id, asset.asset_id, source_out_ms=6000)
        clip.transform = VideoTransform(scale_x=.45, scale_y=.45, position_x=.3 if i == 1 else .72)
    set_audio_master_mode(project, 'mix_all')
    fixture = save_project(project, output/'fixture.2byteproj')
    os.environ.update(TWOBYTEASR_ACCEPTANCE_DIR=str(output), TWOBYTEASR_STARTUP_PROJECT=str(fixture),
                      TWOBYTEASR_ACCEPTANCE_SCENARIO=args.scenario, TWOBYTEASR_STARTUP_OPEN_STUDIO='1',
                      TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1')
    print('EVIDENCE', output, flush=True)
    if args.exe:
        run_hidden_subprocess([str(args.exe.resolve())], cwd=root, purpose='frozen feedback acceptance', timeout=180, check=True)
    else:
        from twobyteasr.studio_acceptance_audit import isolate_acceptance_settings, start_acceptance
        isolate_acceptance_settings()
        from PySide6.QtWidgets import QApplication
        import subtitle_core
        from twobyteasr.ui import MainWindow, _register_bundled_fonts, _app_font
        from twobyteasr.theme_manager import apply_theme
        app = QApplication([])
        _register_bundled_fonts(); app.setFont(_app_font()); apply_theme('warm', app)
        window = MainWindow([], subtitle_core, object(), None)
        window.show()
        window.open_studio_project(str(fixture), mode='edit', source='feedback-acceptance')
        start_acceptance(window)
        app.exec()
    result = json.loads((output/f'{args.scenario}-acceptance.json').read_text(encoding='utf-8'))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    assert 'error' not in result and all(result['checks'].values()), result


if __name__ == '__main__':
    main()
