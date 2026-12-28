"""Project-scoped media health UI and cancellation/generation protection."""
import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtCore import Qt, QRect
from PySide6.QtGui import QImage, QPainter, QColor, QFont
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QMessageBox

from ..media.media_availability import apply_availability, media_available, probe_sources, probe_due, playback_identity_changed

from ..i18n import bind_text

from ..i18n import tr


class StudioMediaAvailability(QObject):
    checked = Signal(object, object, object)
    relink_checked = Signal(object, str, str, int, object)

    def __init__(self, page, layout):
        super().__init__(page)
        self.page = page
        self.pending = False
        self._probe_generation=0
        self.cancelled = threading.Event()
        self.relink_generation = 0
        self.relink_cancel = threading.Event()
        self.gap_visible = False
        self.banner = QFrame(page)
        self.banner.setObjectName('studioMediaWarning')
        row = QHBoxLayout(self.banner)
        self.label = QLabel()
        self.label.setWordWrap(True)
        row.addWidget(self.label, 1)
        self.relink = QPushButton('重新链接 / 查看素材')
        self.relink.clicked.connect(self.choose_offline)
        row.addWidget(self.relink)
        self.batch_relink=QPushButton('同目录批量定位')
        self.batch_relink.clicked.connect(lambda:self.choose_offline(batch=True))
        row.addWidget(self.batch_relink)
        layout.addWidget(self.banner)
        self.banner.hide()
        self.checked.connect(self._apply_checked)
        self.relink_checked.connect(self.apply_relink)
        self.timer = QTimer(self)
        self.timer.setInterval(3000)
        self.timer.timeout.connect(self.check)
        self.timer.start()
        page.destroyed.connect(lambda *_: self.cancelled.set())

    def device_changed(self):
        """A real device notification invalidates cached health, never edits."""
        self._probe_generation+=1
        project=self.page.project
        if project is not None:
            project._media_availability={path:dict(row,next_probe_monotonic=0,failures=0)
                for path,row in getattr(project,'_media_availability',{}).items()}
        timer=getattr(self,'_device_probe_timer',None)
        if timer is None:
            timer=self._device_probe_timer=QTimer(self)
            timer.setSingleShot(True);timer.timeout.connect(self.check)
        timer.start(1000)

    def _apply_checked(self, project, token, results):
        generation,paths=token
        if generation!=self._probe_generation:return
        self.apply(project,paths,results)

    def show_media(self):
        self.page._show_context_panel()
        self.page.context_drawer.setCurrentIndex(self.page.media_pool_tab_index)

    def choose_offline(self, *, batch=False):
        from PySide6.QtWidgets import QInputDialog
        project = self.page.project
        missing = [a for a in project.media_pool if a.offline] if project else []
        if not missing:
            self.show_media()
            return
        selected = str(self.page.timeline.selected_video_clip_id or self.page.timeline.selected_segment_id or '')
        asset_id = next((c.asset_id for t in project.video_tracks for c in t.clips if c.id == selected), '')
        asset = next((a for a in missing if a.asset_id == asset_id), None)
        if asset is None and len(missing) == 1:
            asset = missing[0]
        if asset is None:
            labels = [f'{a.display_name} — {a.canonical_source} [{a.asset_id}]' for a in missing]
            label, ok = QInputDialog.getItem(self.page, '重新链接素材', '选择需要重新链接的脱机素材：', labels, 0, False)
            if not ok or self.page.project is not project:
                return
            asset = missing[labels.index(label)]
        self.choose_relink(asset.asset_id, batch=batch)

    def choose_relink(self, asset_id, *, batch=False):
        from pathlib import Path
        from PySide6.QtWidgets import QFileDialog
        from .studio_media_pool_ui import MEDIA_FILTER
        project = self.page.project
        asset = next((a for a in project.media_pool if a.asset_id == asset_id), None) if project else None
        if asset is None:
            bind_text(self.page.save_state, '该素材已不在当前工程中，请重新选择')
            return
        # Nonexistent/network source directories must not trap the file picker.
        initial = Path.home()
        # Do not stat a sleeping/disconnected drive on the GUI thread.
        path, _ = QFileDialog.getOpenFileName(self.page, tr('重新链接素材'), str(initial), MEDIA_FILTER)
        if path and self.page.project is project:
            self.begin_relink(asset_id, path, batch=batch)

    def cancel_relink(self):
        self.relink_generation += 1
        self.relink_cancel.set()
        bind_text(self.page.media_pool_panel.relink_button, '重新定位')
        bind_text(self.page.save_state, '素材检查已结束')

    def begin_relink(self, asset_id, path, *, batch=False):
        self.cancel_relink()
        project = self.page.project
        asset = next((a for a in project.media_pool if a.asset_id == asset_id), None)
        if asset is None:
            return
        old_path = asset.canonical_source
        from pathlib import Path
        siblings=[(a.asset_id,a.canonical_source) for a in project.media_pool if a is not asset
            and a.offline and Path(a.canonical_source).parent==Path(old_path).parent][:100] if batch else []
        prior_health=dict(getattr(project,'_media_availability',{}))
        generation = self.relink_generation
        event = self.relink_cancel = threading.Event()
        bind_text(self.page.media_pool_panel.relink_button, '取消检查')
        bind_text(self.page.save_state, '正在检查所选素材…')
        def cancelled():
            return event.is_set() or self.cancelled.is_set() or self.page.project is not project
        def work():
            try:
                result = probe_sources([path], decode=True, timeout=6, cancel_check=cancelled)[path]
                matches=[]
                if result['status']=='available' and siblings:
                    from ..media.relocation_identity import verified_relocation
                    for sibling_id, old_source in siblings:
                        if cancelled():raise InterruptedError()
                        candidate=str(Path(path).parent/Path(old_source).name)
                        row=probe_sources([candidate],decode=True,timeout=6,cancel_check=cancelled)[candidate]
                        original=next((a for a in project.media_pool if a.asset_id==sibling_id),None)
                        previous=prior_health.get(old_source,{})
                        if original is not None and original.canonical_source==old_source and verified_relocation(original,row,
                                previous.get('identity') or previous.get('last_verified_identity')):
                            matches.append(dict(asset_id=sibling_id,old_path=old_source,result=row))
                    result=dict(result,batch_matches=matches,batch_checked=len(siblings))
                if not cancelled():
                    self.relink_checked.emit(project, asset_id, old_path, generation, result)
            except InterruptedError:
                pass
            except Exception as exc:
                if not cancelled():
                    self.relink_checked.emit(project, asset_id, old_path, generation,
                        dict(status='error', reason=f'素材检查失败：{exc}', path=path))
        threading.Thread(target=work, name='studio-media-relink', daemon=True).start()

    def apply_relink(self, project, asset_id, old_path, generation, result):
        page = self.page
        if page.project is not project or generation != self.relink_generation:
            return
        self.cancel_relink()
        asset = next((a for a in project.media_pool if a.asset_id == asset_id), None)
        if asset is None or asset.canonical_source != old_path:
            return
        if result['status'] != 'available':
            bind_text(page.save_state, '重新链接失败')
            QMessageBox.warning(page, tr('无法使用所选素材'), result['reason'])
            return
        identity = result['identity']
        required_end = max((clip.source_out_ms for track in (*project.video_tracks, *project.audio_tracks)
                            for clip in track.clips if clip.asset_id == asset_id), default=0)
        warnings = []
        from ..media.relocation_identity import verified_relocation
        previous=getattr(project,'_media_availability',{}).get(old_path,{})
        if not verified_relocation(asset,result,previous.get('identity') or previous.get('last_verified_identity')):
            warnings.append('无法确认所选文件与原素材的身份一致（即使同名）。请确认选择了正确素材；现有剪辑会保留。')
        duration = int(identity.get('duration_ms') or 0)
        from ..media.animated_gif import is_frame_image
        holds = is_frame_image(result['path'])      # a picture lasts as long as its clips: nothing is cut
        if not holds and duration and duration < required_end:
            warnings.append('所选素材比已编辑的源时间范围短，超出新片尾的部分会截断。')
        if not holds and duration and duration < int(asset.duration_ms or 0):
            warnings.append('所选素材比原素材短；会截断超界片段，其他剪点保留。')
        elif duration > int(asset.duration_ms or 0):
            warnings.append('原本直达片尾的末段将延长到新片尾。')
        if asset.video_metadata.get('width') and not identity.get('has_video'):
            warnings.append('所选素材没有视频流。')
        if asset.audio_metadata.get('has_audio') is not False and any(
                c.asset_id == asset_id for t in project.audio_tracks for c in t.clips) and not identity.get('has_audio'):
            warnings.append('所选素材没有音轨，对应音频将无声；原有音频剪辑与音量设置仍会保留。')
        if warnings and QMessageBox.question(page, tr('所选素材与原素材不一致'),
                tr('{value0}\n\n仍要重新链接并保留现有剪辑吗？', value0='\n'.join(warnings)),
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
            return
        from ..timeline.studio_media_commands import media_graph_command
        from ..timeline.studio_media_pool import relink_media_asset
        path = result['path']
        matches=[row for row in result.get('batch_matches',[]) if any(a.asset_id==row['asset_id']
            and a.canonical_source==row['old_path'] for a in project.media_pool)]
        if matches and QMessageBox.question(page,'同目录批量定位',
                f'另有 {len(matches)} 份素材的原身份指纹与新位置一致。\n同时更新这些映射并保留现有剪辑吗？\n未验证或身份不符的素材保持原状。',
                QMessageBox.Yes|QMessageBox.No,QMessageBox.Yes)!=QMessageBox.Yes:
            matches=[]
        def apply_mapping(working):
            relink_media_asset(working,asset_id,path,fingerprint=str(identity.get('fingerprint') or ''),identity=identity)
            for row in matches:
                candidate=row['result'];metadata=candidate['identity']
                relink_media_asset(working,row['asset_id'],candidate['path'],
                    fingerprint=str(metadata.get('fingerprint') or ''),identity=metadata)
            from .nested_sequence_ui import invalidate_relinked_pictures
            invalidate_relinked_pictures(working, {asset_id, *(row['asset_id'] for row in matches)})
        try:
            command=media_graph_command(project,'重新链接素材',apply_mapping)
        except ValueError as refused:      # a locked lane would change
            bind_text(page.save_state, '重新链接失败')
            QMessageBox.warning(page, tr('无法使用所选素材'), tr(str(refused)))
            return
        # Publish verified health before the undo command triggers renderer hydration.
        project._media_availability = {**getattr(project, '_media_availability', {}), path: result}
        for row in matches:project._media_availability[row['result']['path']]=row['result']
        page.undo_stack.push(command)
        page.media_pool_panel.refresh()
        page.relink_button.setVisible(not media_available(project, project.media.path))
        bind_text(page.save_state, '已定位 {count} 份素材 · 可撤销',count=1+len(matches))
        self.refresh()

    @staticmethod
    def reload_project_sources(page):
        from ..media.media_service import GLOBAL_MEDIA_SERVICE
        from ..media.indexed_media import GLOBAL_INDEXED_MEDIA
        from ..playback import paint_sources
        from ..playback.playback_plan import invalidate_playback_plan

        project = page.project
        paint_sources.know(project.media_pool)          # clone stamps follow the files too
        for asset in project.media_pool:
            GLOBAL_MEDIA_SERVICE.invalidate_metadata(asset.canonical_source)
            GLOBAL_INDEXED_MEDIA.invalidate_source(asset.canonical_source)
        invalidate_playback_plan(project, "media_relink")
        page._cancel_waveform_jobs()
        page._reset_av_sync_map()
        timeline = page.timeline
        timeline.set_cache(None)
        timeline.waveform_caches.clear()
        timeline.waveform_clip_keys.clear()
        for name in ("_waveform_envelope_cache", "_waveform_tile_cache",
                     "_waveform_partial_tiles", "_waveform_tile_shown"):
            getattr(timeline, name, {}).clear()
        cut = getattr(page, "_cut_preview", None)
        if cut is not None:
            cut.abandon()
        page.audio_engine.unload()
        page._silence_mix_audio_engines()
        page._active_video_preview_key = ""
        page._active_video_preview_source_path = ""
        page._audio_contract_signature = None
        timeline.refresh_media_graph()
        from ..timeline.studio_sequence_mapper import open_preview_position
        logical, sample, target, _tail = open_preview_position(
            timeline.playhead_ms, timeline._project_duration_ms, page._multitrack_preview_target)
        timeline.set_playhead(logical)
        if target:
            # Relinking can replace bytes at the same path. Force the next
            # handoff to load the file, including at a half-open EOF cursor.
            page.video._media_attached = False
        page._refresh_edit_playback_state()
        page._sync_multitrack_preview_at(sample)
        page._generate_project_waveforms()
        page.ensure_active_subtitle_renderer(reason="media_relink")

    def refresh(self, *, update_timeline=True):
        if getattr(self.page,'_close_requested',False) or getattr(self.page,'timeline',None) is None:
            return
        from shiboken6 import isValid
        if isinstance(self.page.timeline, QObject) and not isValid(self.page.timeline):
            return
        project = self.page.project
        if project is not None:
            # Nest pictures that went missing are drawn again in the background (2026-12-09).
            # A fault there must not take the media banner down with it.
            from .nested_sequence_ui import nested_pictures
            try:
                nested_pictures(self.page).notice()
            except Exception as error:
                trace = getattr(self.page, '_studio_trace', None)
                if trace is not None:
                    trace('NESTED_PICTURES_FAILED', error=f'{type(error).__name__}: {error}'[:300])
        missing = [a for a in project.media_pool if a.offline] if project else []
        states = getattr(project, '_media_availability', {}) if project else {}
        slow = [a for a in project.media_pool if states.get(a.canonical_source, {}).get('status') == 'slow'] if project else []
        self.banner.setVisible(bool(missing or slow))
        if slow and not missing:
            bind_text(self.label, '素材读取较慢 · 字幕可继续编辑；可取消或重新定位（{count} 个）', count=len(slow))
        if missing:
            detail = '全部素材脱机 · 字幕和时间轴仍可编辑、播放' if len(missing) == len(project.media_pool) else '可用素材和字幕可继续编辑、播放'
            from ..playback.audio_playback_graph import solo_track_ids
            selected=solo_track_ids(project)
            linked={g.video_track_id:g.audio_track_id for g in project.av_track_groups}
            bad={a.asset_id for a in missing}
            silent_solos=[t.name for t in (*project.video_tracks,*project.audio_tracks)
                          if (t.id in selected or linked.get(t.id) in selected)
                          and any(c.asset_id in bad and c.timeline_in_ms<=self.page.timeline.playhead_ms<c.timeline_out_ms for c in t.clips)]
            if silent_solos:detail+=' · 独听素材脱机：'+ '、'.join(dict.fromkeys(silent_solos))+'（关闭 S 恢复混音）'
            bind_text(self.label, '{value0} 个素材脱机 · {detail}', value0=len(missing), detail=detail)
            states = getattr(project, '_media_availability', {})
            bind_text(self.label, '\n'.join((f"{a.display_name}：{states.get(a.canonical_source, {}).get('reason', '媒体不可用')}\n{a.canonical_source}" for a in missing)), property='toolTip')
            from .nested_sequence_ui import nested_pictures
            drawing = nested_pictures(self.page).status()
            if drawing:
                bind_text(self.label, drawing[0], **drawing[1])
        if update_timeline:
            self.page.timeline.update()

    def show_gap(self, timeline_ms):
        page = self.page
        if not (getattr(page.video, '_clock_only', False) or not getattr(page.video, '_media_has_video', True)):
            return
        offline = {a.asset_id: a for a in page.project.media_pool if a.offline}
        active = {c.asset_id for t in page.project.video_tracks if t.enabled for c in t.clips
                  if c.enabled and c.timeline_in_ms <= timeline_ms < c.timeline_out_ms and c.asset_id in offline}
        from .nested_sequence_ui import nested_pictures
        redrawn = active and active <= nested_pictures(page).drawing(page.project)
        image = QImage(1920, 1080, QImage.Format_ARGB32_Premultiplied)
        image.fill(QColor('#202124'))
        painter = QPainter(image)
        painter.setPen(QColor('#c4c5c7'))
        painter.setFont(_ui_font(32))
        painter.drawText(QRect(80, 390, 1760, 90), Qt.AlignCenter,
                         tr('正在重画嵌套画面') if redrawn else '媒体脱机' if active else '当前位置没有视频')
        painter.setFont(_ui_font(20))
        painter.drawText(QRect(80, 500, 1760, 140), Qt.AlignHCenter | Qt.TextWordWrap,
                         '、'.join(offline[key].display_name for key in sorted(active)) if active else '字幕与时间轴仍可播放')
        painter.end()
        from ..playback.studio_mpv import VIDEO_OVERLAY_ID
        page.video.publish_compositor_overlay(VIDEO_OVERLAY_ID, image, page.video.rect(),
                                               source_bounds=image.rect(),
                                               context={'caller':'offline_placeholder'})
        self.gap_visible = True

    def clear_gap(self):
        if self.gap_visible:
            from ..playback.studio_mpv import VIDEO_OVERLAY_ID
            self.page.video.remove_compositor_overlay(VIDEO_OVERLAY_ID,force=True)
            self.gap_visible = False

    def check(self):
        page = self.page
        if self.pending or self.cancelled.is_set() or getattr(page, '_close_requested', False):
            return
        project = page.project
        if project is None or not page.isVisible():
            self.refresh()
            return
        paths = tuple(a.canonical_source for a in project.media_pool)
        if not paths:
            self.refresh()
            return
        self.pending = True
        generation=self._probe_generation

        def cancelled():
            return (generation!=self._probe_generation or self.cancelled.is_set()
                or page.project is not project or getattr(page, '_close_requested', False))

        previous = dict(getattr(project, '_media_availability', {}))
        paths = tuple(path for path in paths if probe_due(previous.get(path, {})))
        if not paths:
            self.pending = False
            return

        def work():
            try:
                results = probe_sources(paths, cancel_check=cancelled, decode=True, previous=previous)
                if not cancelled():
                    self.checked.emit(project, (generation,paths), results)
            except (InterruptedError, RuntimeError):
                pass
            finally:
                self.pending = False
        threading.Thread(target=work, name='studio-media-availability', daemon=True).start()

    def apply(self, project, paths, results):
        page = self.page
        if page.project is not project or not set(paths).issubset({a.canonical_source for a in project.media_pool}):
            return
        previous = getattr(project, '_media_availability', {})
        playback_changed = any(playback_identity_changed(previous.get(path, {}), row)
                               for path, row in results.items())
        if apply_availability(project, results):
            self.refresh()
            page.media_pool_panel.refresh()
        elif self.banner.isVisible():
            # The warning can still change with the playhead.
            self.refresh(update_timeline=False)
        if not playback_changed:
            return
        from ..media.media_service import GLOBAL_MEDIA_SERVICE
        from ..media.indexed_media import GLOBAL_INDEXED_MEDIA
        for path, row in results.items():
            GLOBAL_MEDIA_SERVICE.invalidate_metadata(path, row.get('signature'))
            if playback_identity_changed(previous.get(path, {}), row):
                GLOBAL_INDEXED_MEDIA.invalidate_source(path)
        page._audio_contract_signature = None
        from ..playback.playback_plan import invalidate_playback_plan
        invalidate_playback_plan(project, 'media_availability')
        page._active_video_preview_key = ''
        page._sync_multitrack_preview_at(int(page.timeline.playhead_ms))
        page.ensure_active_subtitle_renderer(reason='media_availability')
        page._studio_trace('MEDIA_AVAILABILITY', assets=[dict(asset_id=a.asset_id, offline=a.offline,
            status=results.get(a.canonical_source, {}).get('status')) for a in project.media_pool])

def _ui_font(points):
    """The interface face (随包思源黑体), as everywhere else (2026-11-26)."""
    from ..design.typography import application_font
    font = application_font()
    font.setPointSize(points)
    return font
