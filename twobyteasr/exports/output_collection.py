"""Opt-in, single-recording sidecar. Supply a detached Studio project."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from threading import get_ident
from dataclasses import asdict
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import uuid4

from PySide6.QtCore import QLockFile

from .export_issues import ExportIssue, export_issues, issues_from_error
from .export_validation import validate_output
from .output_delivery import StudioDelivery, length_ms, ranges
from ..subtitle_rules.subtitle_translation import read_records, source_sha
from ..system.processes import run_hidden_subprocess


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                             allow_nan=False).encode()).hexdigest()


def _stamp(path):
    from ..system.cache_identity import file_revision
    return file_revision(path)


def render_identity(render):
    # The proof concerns completed films only. Segment caching, new jobs and
    # explicitly selected encoders must keep their exact execution settings.
    fields = asdict(render.settings)
    request = getattr(render, "auto_quality_request", None)
    if request and fields["codec"] == "h264" and request[:4] == tuple(
            fields[k] for k in ("encoder", "quality_mode", "quality", "preset")):
        fields.update(encoder="auto", quality_mode="auto-quality",
                      quality=request[4], preset=request[5])
    return fields


def _artifact_digests(target, with_cover):
    """Read one consistent pair, including same-name replacements during a long hash."""
    from ..system.cache_identity import digest_file
    paths = [target, target.with_suffix(".cover.png")] if with_cover else [target]
    if any(p.is_symlink() or not p.is_file() or not p.stat().st_size for p in paths):
        raise ValueError("成片或封面不完整")
    stamps = [_stamp(path) for path in paths]
    hashes = [digest_file(path) for path in paths]
    if any(path.is_symlink() or _stamp(path) != stamp for path, stamp in zip(paths, stamps)):
        raise ValueError("核对时成片或封面已被替换，停止签收。")
    return hashes


def _output_proof(target, inputs, with_cover):
    return _digest([inputs, str(target), _artifact_digests(target, with_cover)])


class Collection:
    """Each command commits the selection, versions and queue in one replacement."""
    def __init__(self, project, path, *, follow_revision=False):
        from ..projects.studio_project import require_private_output
        self.path = require_private_output(Path(path).absolute())
        if not self.path.name.endswith(".outputs.json") or self.path.is_symlink():
            raise ValueError("请指定独立的 .outputs.json 清单文件")
        if self.path.resolve() == Path(project.media.path).resolve():
            raise ValueError("清单文件不可覆盖来源")
        self._prepare(project)
        with self._exclusive():
            self._raw = self.path.read_bytes() if self.path.exists() else None
        self._read(project, follow_revision=follow_revision)

    @classmethod
    def readonly(cls, project, raw):
        """Validate an owned snapshot without creating a queue lock beside the source."""
        book = cls.__new__(cls)
        book._prepare(project)
        book._raw = raw
        book._read(project, follow_revision=False)
        return book

    def _prepare(self, project):
        from ..projects.portable_project import collection_identity
        self.duration = project.media.duration_ms
        self.initial_settings = {}
        self._batch_owner = None
        self._source = deepcopy(project)
        self._source.edit_history = []
        self._owners = {cue.id for cue in project.cues}
        if len(self._owners) != len(project.cues):
            raise ValueError("字幕 ID 重复")
        self._identity = collection_identity(project)

    def _read(self, project, *, follow_revision):
        self._data = (json.loads(self._raw) if self._raw is not None else
                      dict(schema=1, source=self._identity, active=None, films={}))
        data = self._data
        from .output_review import bind_revision
        bind_revision(self, project, follow_revision)
        if data["films"] and self.active not in self.ids:
            raise ValueError("找不到上次选取的成片")
        for key, film in data["films"].items():
            if not re.fullmatch("[a-f0-9]{32}", key):
                raise ValueError("成片编号错误")
            film.setdefault("job_id", "")
            film.setdefault("target", "")
            for state in [film["now"], *film["past"], *film["future"]]:
                state.setdefault("more", [])
                state.setdefault("layout", "inherit")
                state.setdefault("host", None)
                self._validate(state)
            if film["status"] == "running":
                film.update(status="failed", issues=[asdict(ExportIssue(
                    "interrupted", "交付中断", "请核对未完成输出后重试"))])

    @property
    def active(self):
        return self._data["active"]

    @property
    def ids(self):
        return tuple(self._data["films"])

    def settings(self, key):
        return deepcopy(self._data["films"][key]["now"])

    def review_plan(self, key, mode="project", cancelled=lambda: False):
        from .output_review import plan
        return plan(self, key, mode, cancelled)

    def review_mark(self, result, token, checked):
        from .output_review import mark
        return mark(self, result, token, checked)

    def receipt(self, key):
        film = self._data["films"][key]
        return {k: deepcopy(film[k]) for k in ("status", "attempts", "issues", "output", "job_id", "target")}

    @contextmanager
    def _exclusive(self):
        lock = QLockFile(str(self.path) + ".queue.lock")
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            raise RuntimeError("清单正由其他作业使用")
        try:
            yield
        finally:
            lock.unlock()

    def _commit(self, data):
        if self._batch_owner == get_ident():
            self._replace(data)
        else:
            with self._exclusive():
                self._replace(data)

    def _replace(self, data):
        raw = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        if self.path.is_symlink() or (self.path.read_bytes() if self.path.exists() else None) != self._raw:
            raise RuntimeError("清单文件已变动，请重新打开")
        with NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.replace(f.name, self.path)
        finally:
            Path(f.name).unlink(missing_ok=True)
        self._raw, self._data = raw, data

    def _validate(self, state):
        m = self._source.media
        if set(state)-{"story"} != set(self._defaults("")) or not str(state["name"]).strip():
            raise ValueError("成片字段不完整")
        if any(type(state[k]) is not int for k in
               ("start", "end", "width", "height", "cover", "size", "gain", "bitrate")):
            raise ValueError("需要整数")
        if not 0 <= state["start"] <= state["cover"] < state["end"] <= m.duration_ms:
            raise ValueError("封面需在剪辑范围内，剪点不可超过来源")
        if state["layout"] not in ("inherit","fit","follow","dual"):
            raise ValueError("未知构图模式")
        if state["layout"] == "dual" and not state["host"]:
            raise ValueError("请先在工作台框选主播")
        for a, b in ranges(state):
            if type(a) is not int or type(b) is not int or not 0 <= a < b <= m.duration_ms or b-a < 50:
                raise ValueError("片段需在来源内且至少 50 毫秒")
        if "story" in state:
            from .story_chapters import validate
            validate(state["story"],ranges(state))
        if any(n % 2 or not 16 <= n <= 8192 for n in (state["width"], state["height"])):
            raise ValueError("画面宽高需为 16 至 8192 的偶数")
        if not (-60 <= state["gain"] <= 12 and 6 <= state["size"] <= 500
                and 64 <= state["bitrate"] <= 200000):
            raise ValueError("音量、字号或码率超出范围")
        if any(type(state[k]) is not bool for k in ("audio", "translated")):
            raise ValueError("音频与翻译开关错误")
        for cue, text in state["corrections"].items():
            if ((cue not in self._owners and cue not in self._retained_corrections)
                    or not isinstance(text, str) or not text.strip()):
                raise ValueError("请确认原字幕与勘误文字")

    def _defaults(self, name):
        m = self._source.media
        bilingual = self._source.studio_state.get("bilingual", {})
        return dict(name=name, start=0, end=m.duration_ms, width=m.width or 1920,
                    height=m.height or 1080, size=round(self._source.styles[0].font_size),
                    gain=0, cover=0, audio=True, translated=bilingual.get("mode") == "bilingual",
                    bitrate=6000, corrections={}, more=[], layout="inherit", host=None)

    def accept_ranges(self, pairs, append=False):
        cuts = [list(pair) for pair in pairs]
        if not cuts:
            raise ValueError("尚无有效片段")
        if append:
            if not self.active:
                raise ValueError("请先建立成片")
            self.edit(more=self.settings(self.active)["more"]+cuts)
            return self.active
        return self.add(f"成片 {len(self.ids)+1}",initial=cuts[0],more=cuts[1:])

    def accept_story(self, plan):
        """Create one film from a reviewed selection without rewriting its source."""
        from .story_chapters import from_plan
        from ..media.danmaku_binding import normalized_source
        from ..timeline.studio_edit_sequence import sequence_of
        source = self._source
        if (source.project_id!=plan.project_id or normalized_source(source.media.path)!=plan.source
                or source.media.duration_ms!=plan.duration or not sequence_of(source).is_identity()
                or len(source.video_tracks)!=1):
            raise ValueError("录播或工程已变化，未创建成片")
        items = plan.candidates()
        if not items or any(not c.clip_range or c.status!="accepted"
                            or normalized_source(c.source_path or source.media.path)!=plan.source for c in items):
            raise ValueError("请先核对候选来源和剪点")
        cuts = [list(c.clip_range) for c in items]
        return self.add(f"成片 {len(self.ids)+1}",initial=cuts[0],more=cuts[1:],story=from_plan(plan))

    def add(self, name, duplicate=False, *, initial=None, more=None, story=None):
        state = dict(self.settings(self.active), name=name) if duplicate else self._defaults(name)
        if not duplicate:
            state.update(deepcopy(self.initial_settings))
            state["more"] = more or []
            if story is not None:
                state["story"] = deepcopy(story)
        if initial:
            state.update(start=initial[0], end=initial[1], cover=initial[0])
        self._validate(state)
        data = deepcopy(self._data)
        key = data["active"] = uuid4().hex
        data["films"][key] = dict(now=state, past=[], future=[], status="draft",
                                  attempts=0, issues=[], output="", job_id="", target="")
        self._commit(data)
        return key

    def switch(self, key):
        if key not in self.ids:
            raise KeyError(key)
        self._commit(dict(self._data, active=key))

    def _change(self, changes, direction=None):
        data = deepcopy(self._data)
        for key, change in changes.items():
            film = data["films"][key]
            if film["status"] == "running":
                raise RuntimeError("交付中，请稍候")
            old = film["now"]
            if direction:
                if not film[direction]:
                    return
                state = film[direction].pop()
                film["future" if direction == "past" else "past"].append(old)
            else:
                state = dict(old, **deepcopy(change))
                self._validate(state)
                if old == state:
                    continue
                film["past"].append(old)
                film["future"].clear()
            film.update(now=state, status="draft", issues=[], output="", job_id="", target="")
        self._commit(data)

    def edit(self, *, _part_order=None, **changes):
        old = self.settings(self.active)
        if "story" in old and (_part_order is not None or {"start","end","more"} & changes.keys()):
            from .story_chapters import reconcile
            changes["story"] = reconcile(old,dict(old,**changes),_part_order)
        self._change({self.active: changes})

    def correct(self, cue, text, targets=()):
        if cue not in self._owners:
            raise ValueError("请确认原字幕与勘误文字")
        changes = {}
        for key in (self.active, *targets):
            corrections = self.settings(key)["corrections"]
            corrections[cue] = text
            changes[key] = dict(corrections=corrections)
        self._change(changes)

    def undo(self):
        self._change({self.active: None}, "past")

    def redo(self):
        self._change({self.active: None}, "future")

    def project(self, key):
        state = self.settings(key)
        result = deepcopy(self._source)
        for cue in result.cues:
            if cue.id in state["corrections"]:
                cue.text = state["corrections"][cue.id]
        if state["translated"]:
            result.studio_state.setdefault("bilingual", {})["mode"] = "bilingual"
        else:
            result.studio_state["bilingual"] = {"mode": "original"}
            result.studio_state["bilingual_mode"] = False
        if state["size"] != round(self._source.styles[0].font_size):
            for style in result.styles:
                style.font_size = state["size"]
        return result

    def locate(self, key, issue, page):
        from .export_issues_ui import locate_issue
        if page.session.project.project_id != self._source.project_id:
            raise ValueError("请先打开对应来源")
        self.switch(key)
        if issue.cue_id:
            return locate_issue(page, issue)
        page.video.set_paused(True)
        page._seek(issue.start_ms / 1000)
        return True

    def host_box(self):
        for track in self._source.video_tracks:
            for clip in track.clips:
                if clip.effects.get("dual_view"):
                    from ..caption_style.dual_view import region
                    return region(clip.effects,clip.source_in_ms)
        raise ValueError("请在 LAYOUT-22 工作台框选主播小窗")

    def compose(self, key):
        from .output_delivery import compose
        return compose(self.project(key), self.settings(key))

    def check(self, key, ffmpeg):
        if self.settings(key)["layout"] != "inherit" or self._source.studio_state.get("portrait_canvas"):
            self.compose(key)
        return tuple(dict.fromkeys(issue for a, b in ranges(self.settings(key))
                                   for issue in self._interval(key, ffmpeg, a, b)))

    def _interval(self, key, ffmpeg, start, end):
        from ..timeline.studio_edit_sequence import projected_cues, source_cue_id_of
        p, s = self.project(key), self.settings(key)
        issues = list(export_issues(p, start_ms=start, end_ms=end))
        media = Path(p.media.path)
        if not media.is_file():
            issues.append(ExportIssue("offline", "来源离线", str(media), start_ms=start))
        else:
            probe = Path(ffmpeg).with_name("ffprobe" + Path(ffmpeg).suffix)
            result = run_hidden_subprocess(
                [str(probe), "-v", "error", "-show_streams", "-of", "json", str(media)],
                purpose="inspect recording streams", capture_output=True, timeout=15, check=True)
            streams = json.loads(result.stdout)["streams"]
            video = next((v for v in streams if v["codec_type"] == "video"), None)
            if not video:
                issues.append(ExportIssue("video", "缺少影像", str(media)))
            elif video.get("duration") not in (None, "N/A") and float(video["duration"])*1000 + 50 < end:
                issues.append(ExportIssue("duration", "录像长度不足", str(media), start_ms=end))
            if s["audio"] and not any(v["codec_type"] == "audio" for v in streams):
                issues.append(ExportIssue("audio", "缺少音频", "请确认来源或选择无声输出"))
        if s["audio"] and s["gain"] > 0:
            issues.append(ExportIssue("gain", "音量已提高", "请复核峰值", False, start_ms=start))
        assets = {item.asset_id: item for item in p.media_pool}
        tracks = list(p.video_tracks) + (list(p.audio_tracks) if s["audio"] else [])
        for track in tracks:
            if not track.enabled or track.muted:
                continue
            for clip in track.clips:
                if (not getattr(clip, "enabled", True) or clip.timeline_out_ms <= start
                        or clip.timeline_in_ms >= end):
                    continue
                asset = assets.get(clip.asset_id)
                if asset is None or asset.offline or not Path(asset.canonical_source).is_file():
                    issues.append(ExportIssue("offline", "剪辑素材离线", clip.asset_id,
                                              track_id=track.id, start_ms=clip.timeline_in_ms))
        records = read_records(p)
        for cue in projected_cues(p, domain="timeline"):
            if cue.end_ms <= start or cue.start_ms >= end:
                continue
            owner = cue.id if cue.id in self._owners else source_cue_id_of(cue.id)
            pos = dict(cue_id=owner, view_id=cue.id, start_ms=cue.start_ms, end_ms=cue.end_ms)
            if cue.start_ms < 0 or cue.end_ms > p.media.duration_ms or cue.end_ms <= cue.start_ms:
                issues.append(ExportIssue("bounds", "字幕越界", "请修正来源时间", **pos))
            elif cue.start_ms < start or cue.end_ms > end:
                issues.append(ExportIssue("trim", "剪点截断字幕", "请确认截断位置", False, **pos))
            record = records.get(owner, {})
            if s["translated"] and cue.text.strip() and (
                    not str(record.get("text") or "").strip()
                    or record.get("source_sha") != source_sha(cue.text)):
                issues.append(ExportIssue("translation", "缺少有效翻译", "请补译或关闭双语",
                                          layer="translation", **pos))
        if not any(i.blocking for i in issues):
            from .export_timeline import export_project_snapshot
            from .output_caption_layout import require_layout_fit
            snapshot = export_project_snapshot(p, start_ms=start, end_ms=end,
                                               width=s["width"], height=s["height"])
            try:
                require_layout_fit(snapshot)
            except ValueError as exc:
                issues.append(ExportIssue("layout", "字幕超出画面", str(exc), start_ms=start))
        return tuple(issues)

    def _record(self, key, status, issues, **values):
        data = deepcopy(self._data)
        data["films"][key].update(status=status, issues=[asdict(i) for i in issues], **values)
        self._commit(data)

    def batch(self, ffmpeg, folder, render, *, retry=None, progress=None):
        """Blocking worker API. Render receives a detached project, settings and fresh target."""
        with self._exclusive():
            self._batch_owner = get_ident()
            try:
                return self._run(ffmpeg, folder, render, retry, progress)
            finally:
                self._batch_owner = None

    def _check_artifact(self, key, target, *, cover=False, publish=False, producer=None, final_inputs=None):
        # A completed queue entry proves execution, not ownership of the
        # bytes currently at that path. Persist the film before cover work.
        film = self._data["films"][key]
        token = film["submitted_proof"]
        field = "covered_proof" if cover else "rendered_proof"
        hashes = _artifact_digests(target, cover)
        if cover:
            if _digest([token, str(target), hashes[:1]]) != film.get("rendered_proof"):
                raise ValueError("产生封面时成片已被替换，停止签收。")
        elif publish or producer is not None:
            if not producer or hashes[0] != producer:
                raise ValueError("成片与输出端交付内容不符或缺少证明，请复制成片再交付。")
            # Recovery in the queue can complete before the sidecar is
            # reopened. Only the original movie can obtain that first proof.
            publish = publish or not film.get("rendered_proof")
        evidence = _digest([token, str(target), hashes])
        if publish:
            data = deepcopy(self._data)
            data["films"][key][field] = evidence
            if not cover:
                data["films"][key].pop("covered_proof", None)
            self._commit(data)
        elif evidence != film.get(field):
            raise ValueError("成片或封面已被替换，或缺少交付证明。请复制成片再交付。")
        if final_inputs is not None:
            # Derive both proofs from the very same checked bytes. The
            # full-file pass formerly spent here now occurs before publication.
            return _digest([final_inputs, str(target), hashes])

    def _input_proof(self, key, render):
        from ..media.media_availability import export_sources
        from .video_export import capture_video_graph
        project = self._source
        settings = self.settings(key)
        paths = {project.media.path}
        if project.video_tracks:
            graph = capture_video_graph(deepcopy(project))
            for start, end in ranges(settings):
                paths.update(export_sources(graph, start, end))
        options = None
        if isinstance(render, StudioDelivery):
            options = [render.project_path, render_identity(render), render.delivery, render.force, render.parallel]
        return _digest([1, str(self.path), self._identity, key, settings, options, self._project_proof,
                        [(str(path), _stamp(path)) for path in sorted(paths, key=str)]])

    def _run(self, ffmpeg, folder, render, retry, progress):
        if retry is not None and self.receipt(retry)["status"] not in ("failed", "cancelled"):
            raise ValueError("只能重试失败的成片")
        # Detached project. Include authored layers, audio, translations and recipes,
        # beyond the legacy sidecar identifier (media, captions and styles).
        p = self._source
        self._project_proof = _digest([p.style_recipes, p.effects, p.render_settings,
            p.edit_sequence, p.studio_state, p.generation_metadata, p.asr_evidence,
            [asdict(x) for lane in (p.video_tracks, p.audio_tracks, p.media_pool, p.speakers) for x in lane]])
        studio = isinstance(render, StudioDelivery)
        if retry is None:
            for key in self.ids:
                receipt = self.receipt(key)
                if receipt["status"] != "done":
                    continue
                prior = Path(receipt["output"])
                if not prior.is_file():
                    self._record(key, "failed", [ExportIssue("missing", "成片已移走", "请核对后重试")],
                                 target="", job_id="", output="", proof=None)
                    continue
                try:
                    expected = _output_proof(prior, self._input_proof(key, render), studio)
                    if expected == self._data["films"][key].get("proof"):
                        continue
                except (ValueError, OSError, TypeError):
                    pass
                # Never overwrite a displaced film or attach its old queue job.
                self._record(key, "draft", (), target="", job_id="", output="", proof=None)
        keys = (retry,) if retry is not None else tuple(
            k for k in self.ids if self.receipt(k)["status"] in ("draft", "blocked", "queued"))
        for key in keys:
            self._record(key, "queued", ())
        for key in keys:
            if isinstance(render, StudioDelivery) and render.stop.is_set():
                self._record(key, "cancelled", ())
                continue
            if progress:
                progress(key)
            s, p = self.settings(key), self.project(key)
            issues = []
            try:
                issues.extend(self.check(key, ffmpeg))
            except Exception as exc:
                issues.extend(issues_from_error(p, exc))
            if any(i.blocking for i in issues):
                self._record(key, "blocked", issues)
                continue
            attempts = self.receipt(key)["attempts"] + 1
            self._record(key, "running", issues, attempts=attempts)
            try:
                from ..projects.studio_project import require_private_output
                prior = self.receipt(key)
                directory = Path(folder).resolve() / (key + "-" + uuid4().hex)
                if prior["job_id"]:
                    target = Path(prior["target"])
                    if not target.parent.name.startswith(key+"-") or target.stem != "film" or target.suffix not in (".mp4",".mkv",".mov",".webm",".flv"):
                        raise ValueError("工作与输出路径不符")
                else:
                    require_private_output(directory)
                    directory.mkdir(parents=True)
                    target = directory / ("film."+render.settings.container if isinstance(render, StudioDelivery) else "film.mp4")
                require_private_output(target)
                before = self._input_proof(key, render)
                if isinstance(render, StudioDelivery):
                    # queue.retry executes the immutable job already submitted.
                    # Never certify that job using a new input/settings snapshot.
                    previous = prior["job_id"]
                    if previous:
                        expected = _digest([before, previous, str(target)])
                        if self._data["films"][key].get("submitted_proof") != expected:
                            raise ValueError("来源或交付设置已改变，或旧工作没有可验证的记录。请复制成片再交付。")
                    render.submit(self, key, target, previous,
                                  lambda jid: self._record(key, "running", issues,
                                                           job_id=jid, target=str(target),
                                                           submitted_proof=_digest([before, jid, str(target)])))
                else:
                    render(p, deepcopy(s), target)
                if self._input_proof(key, render) != before or target.is_symlink():
                    raise RuntimeError("来源或输出路径变动")
                issues.extend(inspect_output(ffmpeg, target, s))
                if any(i.blocking for i in issues):
                    raise RuntimeError("成片验证未通过")
                if studio:
                    proof = self._check_artifact(key, target, cover=True, final_inputs=before)
                else:
                    proof = _output_proof(target, before, False)
            except InterruptedError:
                self._record(key, "cancelled", issues)
            except Exception as exc:
                issues.append(ExportIssue("delivery", "交付失败", str(exc), stage="输出验证"))
                self._record(key, "failed", issues)
            else:
                from .output_review import delivery_proof
                review = delivery_proof(self, key, render if studio else None, target)
                self._record(key, "done", issues, output=str(target), proof=proof,
                             review=review, review_marks={})
        return {key: self.receipt(key) for key in self.ids}


def inspect_output(ffmpeg, target, s):
    duration = length_ms(s) / 1000
    data = validate_output(ffmpeg, target, duration=duration, expected_audio=s["audio"])
    video = next(v for v in data["streams"] if v["codec_type"] == "video")
    if (video["width"], video["height"]) != (s["width"], s["height"]):
        raise ValueError("输出尺寸不符")
    for stream in data["streams"]:
        if stream["codec_type"] == "audio" and stream.get("duration") not in (None, "N/A"):
            if abs(float(stream["duration"]) - duration) > .15:
                raise ValueError("音频长度不符")
    args = [str(ffmpeg), "-hide_banner", "-nostdin", "-nostats", "-threads", "1",
            "-i", str(target), "-vf", "blackdetect=d=0.2:pic_th=0.98"]
    if s["audio"]:
        args.extend(["-af", "volumedetect"])
    scan = run_hidden_subprocess([*args, "-f", "null", "-"], purpose="delivery picture and audio",
                                 capture_output=True, check=True, timeout=max(15, duration*2))
    log = scan.stderr.decode(errors="replace")
    def source_time(ms):
        for a,b in ranges(s):
            if ms < b-a:
                return a+ms
            ms -= b-a
        return ranges(s)[-1][1]

    rows = []
    for start, end in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", log):
        rows.append(ExportIssue("black", "连续黑画面", "请确认是否刻意淡出",
                                float(end)-float(start) >= duration-.05,
                                start_ms=source_time(round(float(start)*1000)),
                                end_ms=source_time(round(float(end)*1000)), stage="输出验证"))
    peak = re.search(r"max_volume: ([-\d.]+) dB", log)
    if s["audio"] and (not peak or float(peak[1]) <= -80):
        rows.append(ExportIssue("silent", "音频近乎无声", "请核对音量", False,
                                start_ms=s["start"], stage="输出验证"))
    return rows
