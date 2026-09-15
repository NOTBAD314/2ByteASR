"""Bounded normal-window reproduction of the September user failures."""
import json
import os
import time
import traceback

from PySide6.QtCore import QTimer, Qt, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QLineEdit, QToolButton


def start(window, out):
    page = window.studio_page
    started = time.monotonic()
    config = json.loads((out/'audit-config.json').read_text('utf8')) if (out/'audit-config.json').exists() else {}
    result = {'steps': [], 'error': '', 'input_method': 'QTest normal widgets'}
    from .build_identity import load_build_identity
    result['identity'] = load_build_identity().to_dict()
    stage = ['ready']

    def snapshot(label):
        from .studio_performance import performance_snapshot
        row = performance_snapshot(page, compact=True)
        row['label'] = label
        row['track_ids'] = [s.id for s in page.project.speakers]
        row['media'] = [dict(id=a.asset_id, offline=a.offline) for a in page.project.media_pool]
        row['caption'] = page.subtitle_visibility_trace(reason='user_acceptance')
        row['cues'] = [dict(id=c.id, speaker=c.speaker_id, text=c.text)
                       for c in page.session.runtime.cues_at(page.timeline.playhead_ms)]
        result['steps'].append(row)
        from .processes import run_hidden_subprocess
        # Capturing is an audit step; do not count it as playback timing.
        run_hidden_subprocess([str(out.parents[2]/'tools/ffmpeg/bin/ffmpeg.exe'), '-v', 'error', '-f', 'lavfi',
            '-i', f'gfxcapture=hwnd={int(window.winId())}:max_framerate=10:capture_cursor=0',
            '-vf', 'hwdownload,format=bgra', '-frames:v', '1', '-y', str(out/(label+'.png'))],
            timeout=10, purpose='actual acceptance window pixels')

    def finish():
        timer.stop()
        page.video.set_paused(True)
        (out/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf8')
        page.undo_stack.setClean()
        window.close()

    def tick():
        try:
            if time.monotonic()-started > 40:
                raise TimeoutError('user acceptance readiness/playback exceeded 40 seconds')
            if stage[0] == 'ready':
                if not page._readiness.ready:
                    if page._readiness.profile.get('error'):
                        raise RuntimeError(str(page._readiness.profile['error']))
                    return
                stage[0] = 'settle'
                result['ready_seconds'] = time.monotonic()-started
                QTimer.singleShot(1200, lambda: stage.__setitem__(0, 'relink' if config.get('relink_path') else 'play'))
            elif stage[0] == 'relink':
                stage[0] = 'relink-select'
                snapshot('offline')
                result['old_path'] = page.project.media_pool[0].canonical_source
                QTest.mouseClick(page.media_availability.relink, Qt.LeftButton)
            elif stage[0] == 'relink-select':
                stage[0] = 'relink-wait'
                tree = page.media_pool_panel.assets
                snapshot('media-pool')
                QTest.mouseClick(tree.viewport(), Qt.LeftButton, pos=tree.visualItemRect(tree.topLevelItem(0)).center())
                assert page.media_pool_panel.selected_asset_id(), 'Normal media selection did not select an asset'
                QApplication.setAttribute(Qt.AA_DontUseNativeDialogs, True)
                def fill_dialog():
                    dialog = next((w for w in QApplication.topLevelWidgets() if isinstance(w, QFileDialog) and w.isVisible()), None)
                    if dialog is None:
                        result['dialog_not_opened'] = True
                        return
                    field = dialog.findChild(QLineEdit, 'fileNameEdit')
                    clip = QApplication.clipboard(); old = clip.text()
                    clip.setText(config['relink_path'])
                    QTest.mouseClick(field, Qt.LeftButton)
                    QTest.keyClick(field, Qt.Key_A, Qt.ControlModifier)
                    QTest.keyClick(field, Qt.Key_V, Qt.ControlModifier)
                    clip.setText(old)
                    QTest.keyClick(field, Qt.Key_Return)
                QTimer.singleShot(250, fill_dialog)
                QTest.mouseClick(page.media_pool_panel.relink_button, Qt.LeftButton)
            elif stage[0] == 'relink-wait':
                if page.project.media_pool[0].canonical_source != config['relink_path']:
                    return
                snapshot('relinked')
                button = next(w for w in page.findChildren(QToolButton) if w.toolTip() == '撤销 (Ctrl+Z)')
                QTest.mouseClick(button, Qt.LeftButton)
                stage[0] = 'undo-wait'
            elif stage[0] == 'undo-wait':
                if page.project.media_pool[0].canonical_source != result['old_path']:
                    return
                result['relink_undo'] = True
                snapshot('relink-undone')
                button = next(w for w in page.findChildren(QToolButton) if w.toolTip() == '重做 (Ctrl+Y)')
                QTest.mouseClick(button, Qt.LeftButton)
                stage[0] = 'redo-wait'
            elif stage[0] == 'redo-wait':
                if page.project.media_pool[0].canonical_source != config['relink_path']:
                    return
                result['relink_redo'] = True
                stage[0] = 'settle'
                QTimer.singleShot(1500, lambda: stage.__setitem__(0, 'play'))
            elif stage[0] == 'play':
                stage[0] = 'playing'
                snapshot('ready')
                result['start_ms'] = page.timeline.playhead_ms
                page.volume_slider.setValue(12)
                page.audio_engine.capture_pcm('backend', True)
                QTest.mouseClick(page.play_button, Qt.LeftButton)
                QTimer.singleShot(3000, lambda: stage.__setitem__(0, 'end'))
            elif stage[0] == 'end':
                stage[0] = 'finished'
                snapshot('playing')
                audio = page.audio_engine.telemetry_snapshot()
                result['checks'] = dict(
                    offline_count=sum(a.offline for a in page.project.media_pool)==config.get('offline_count',2),
                    progress=page.timeline.playhead_ms-result['start_ms'] > 1500,
                    consumed_audio=(audio.get('sink_consumed_rms', 0)>0) == config.get('has_audio',True),
                    notification=page.media_availability.banner.isVisible(),
                )
                if config.get('expected_cue_count'):
                    result['checks']['all_cues_prepared'] = all(len(row['caption'].get('rendered_cue_ids', ())) == config['expected_cue_count'] for row in result['steps'])
                    result['checks']['all_cues_expected'] = all(len(row['caption'].get('expected_cue_ids', ())) == config['expected_cue_count'] for row in result['steps'])
                    result['checks']['all_cues_have_pixels'] = all(len(row['caption'].get('cue_pixels', ())) == config['expected_cue_count'] and all(c.get('alpha_nonzero',0)>0 for c in row['caption']['cue_pixels']) for row in result['steps'])
                if config.get('track_actions'):
                    QTest.mouseClick(page.play_button,Qt.LeftButton)
                    stage[0]='track-delete'
                else:finish()
            elif stage[0] == 'track-delete':
                stage[0]='track-delete-settle'
                result['tracks_before']=[s.id for s in page.project.speakers]
                rect=page.timeline._track_layout()[0][result['tracks_before'][0]]
                QTest.mouseClick(page.timeline,Qt.LeftButton,pos=QPoint(214,round(rect.center().y())))
                QTimer.singleShot(1800,lambda:stage.__setitem__(0,'track-undo'))
            elif stage[0] == 'track-undo':
                snapshot('track-deleted')
                result['checks']['delete_button']=len(page.project.speakers)==len(result['tracks_before'])-1
                button=next(w for w in page.findChildren(QToolButton) if w.toolTip()=='撤销 (Ctrl+Z)')
                QTest.mouseClick(button,Qt.LeftButton)
                stage[0]='track-undo-settle'
                QTimer.singleShot(1800,lambda:stage.__setitem__(0,'track-key'))
            elif stage[0] == 'track-key':
                snapshot('track-undo')
                result['checks']['track_undo']=[s.id for s in page.project.speakers]==result['tracks_before']
                sid=result['tracks_before'][1];rect=page.timeline._track_layout()[0][sid]
                QTest.mouseClick(page.timeline,Qt.LeftButton,pos=QPoint(75,round(rect.center().y())))
                QTest.keyClick(page.timeline,Qt.Key_Delete)
                result['checks']['header_delete']=sid not in {s.id for s in page.project.speakers}
                stage[0]='track-key-settle'
                QTimer.singleShot(1800,lambda:stage.__setitem__(0,'track-done'))
            elif stage[0] == 'track-done':
                snapshot('track-key-deleted')
                button=next(w for w in page.findChildren(QToolButton) if w.toolTip()=='撤销 (Ctrl+Z)')
                QTest.mouseClick(button,Qt.LeftButton)
                stage[0]='track-final-settle'
                QTimer.singleShot(1800,lambda:stage.__setitem__(0,'track-final'))
            elif stage[0] == 'track-final':
                snapshot('track-restored')
                result['checks']['restored_pixels']=len(result['steps'][-1]['caption'].get('rendered_cue_ids',[]))==len(result['tracks_before'])
                finish()
        except Exception:
            result['error'] = traceback.format_exc()
            finish()
    timer = QTimer(window)
    timer.setInterval(50)
    timer.timeout.connect(tick)
    timer.start()
