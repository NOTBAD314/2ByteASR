"""Bounded local measurements and conservative preferences for fresh recognition."""
from __future__ import annotations

from bisect import bisect_left
from pathlib import Path
import subprocess

from .adaptive_intent import PARTICLE, SOUND
from ..recognition.speech_coverage import _content, union

_BYTES_PER_MS = 16 * 4  # 16 kHz mono f32le


def _pitch_change(frames):
    """P90−P10 in semitones. Discard the pitch contour and absolute pitch."""
    import numpy as np

    # A periodicity check excludes unvoiced frames. This describes the mixed
    # signal, not an isolated voice or a speaker identity.
    centered = frames - frames.mean(axis=1, keepdims=True)
    spectrum = np.fft.rfft(centered, n=2048, axis=1)
    corr = np.fft.irfft(abs(spectrum)**2, n=2048, axis=1)
    band = corr[:, 36:268]
    lag = np.argmax(band, axis=1) + 36
    voiced = (corr[:, 0] > 1e-5) & (band.max(axis=1) > .5 * corr[:, 0])
    if voiced.sum() < 4:
        return None
    low, high = np.percentile(lag[voiced], [10, 90])
    return round(float(12 * np.log2(high / low)), 2)


def _decode(path, start_ms, duration_ms, stream):
    from ..system.platform_media import ffmpeg_tool
    from ..system.processes import popen_hidden_subprocess

    ffmpeg = str(ffmpeg_tool())
    args = [ffmpeg, "-v", "error", "-nostdin", "-threads", "1", "-protocol_whitelist", "file,pipe",
            "-ss", f"{start_ms/1000:.6f}", "-i", str(path), "-map", f"0:a:{stream}",
            "-vn", "-sn", "-dn", "-t", f"{duration_ms/1000:.3f}", "-ac", "1", "-ar", "16000",
            "-f", "f32le", "pipe:1"]
    with popen_hidden_subprocess(args, purpose="local audio statistics", log_command=[ffmpeg],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
        try:
            output, _ = child.communicate(timeout=1.2)
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate()
        return output if child.returncode == 0 else b""


def enrich(item, media_path):
    """On the storage worker, sample at most 4 s of an explicit mark plus 1 s each side."""
    result = dict(item)
    if (not media_path or item.get("kind") not in SOUND - {"exclude"}
            or item.get("origin", "explicit") != "explicit"):
        return result
    try:
        path = Path(media_path)
        if not path.is_absolute() or path.as_posix().startswith("//") or not path.is_file():
            return result
        start, end = int(item["start_ms"]), int(item["end_ms"])
        if start < 0 or end - start < 200:
            return result
        start += max(0, (end-start-4000)//2)
        end = min(start+4000, end)
        low = max(0, start-1000, int(item.get("offset_ms", 0)))
        if low > start:
            return result
        data = _decode(path, low + float(item.get("lead_ms", 0)), end-low+1000, int(item.get("audio_stream", 0)))
        if len(data) < (end-low)*_BYTES_PER_MS:
            return result
        import numpy as np
        from ..recognition.recording_foreground import _frames, _levels

        pcm = np.frombuffer(data, dtype="<f4")
        a, b = (start-low)/1000, (end-low)/1000
        frames = _frames(pcm, a, b)
        peak = float(_levels(frames).max())
        if not -80 < peak <= 0 or not np.isfinite(pcm).all():
            return result
        result["level_db"] = round(peak, 2)
        neighbors = np.concatenate((_frames(pcm, 0, a), _frames(pcm, b, b+1)))
        if len(neighbors) >= 5:
            result["contrast_db"] = round(float(np.percentile(_levels(neighbors), 96))-peak, 2)
        pitch = _pitch_change(frames)
        if pitch is not None:
            result["pitch_change"] = pitch
    except (ImportError, KeyError, OSError, OverflowError, RuntimeError, TypeError, ValueError, subprocess.SubprocessError):
        pass  # A missing decoder, track or source must not lose the human label.
    return result


def for_recording(context):
    """What the memory may say in the checks of this recording, or None when it is off or has nothing to say.

    What a person said about this very recording holds in every mode and on a resumed task.
    Habits learned elsewhere need the automatic mode and the plan frozen when the task began.
    """
    from copy import copy
    from .adaptive_policy import for_task, read_plan
    if getattr(context, "shard_id", None) or getattr(context, "language_guard_repair", False):
        return None
    plan = None if getattr(context, "resume", False) else for_task(context)
    learned = bool(plan and plan.automatic and plan.settings["adapt"] and plan.valid())
    if learned:
        plan = copy(plan)
    else:
        try:
            plan = read_plan(context)
        except Exception as error:
            from ..diagnostics.event_log import emit
            emit("adaptive_memory.unreadable", level="WARN", result="words_kept", error=type(error).__name__)
            return Unreadable()
        if plan is None or not plan.kept:
            return None
    plan.outlives_edits = True  # an edit in the workbench meanwhile takes nothing back
    return Preferences(plan, learned=learned)


class Unreadable:
    """The memory exists but did not answer: it may hold a protected word, so every last word stays."""
    readable = False

    @property
    def plan(self):
        return self

    def valid(self):
        return True

    def priority(self, finding):
        return 0

    def word_history(self, char):
        return dict(removed=0, restored=0)

    def protects_word(self, start, end, char):
        return True

    def protect(self, finding, pcm):
        return finding["kind"] == "unsupported_tail"


class Preferences:
    """May veto a proposed removal or prioritize a recheck. Never author a removal."""
    readable = True

    def __init__(self, plan, *, learned=True):
        self.plan = plan
        self.learned = learned
        self.voice = union([row for row in plan.sound if row["kind"] in {"speech", "game_voice", "singalong"}]
                           + [row for row in plan.kept if not row["word"]])
        self.starts = [start for start, _ in self.voice]
        self.pitch_budget = 12
        self.endings = {}
        if not learned:
            return
        blocked = set()
        minimum = {"strict": 5, "normal": 3, "flexible": 2}[plan.settings["strength"]]
        for rules in plan.tail.values():
            for r in rules:
                src = _content(r["source"])
                key = src[-3:]
                if r["status"] != "active" or r["negative"] or src[:-1] != _content(r["target"]):
                    blocked.add(key)
                elif (len(src) >= 5 and r["positive"] >= minimum and r["level"] >= (3 if minimum == 5 else 2)
                      and not PARTICLE.search(src)
                      and any(k in r["scope"] for k in ("project", "streamer", "game", "series"))):
                    self.endings[key] = max(self.endings.get(key, 0), r["level"])
        for key in blocked:
            self.endings.pop(key, None)

    def priority(self, finding):
        return self.endings.get(_content(finding["text"])[-3:], 0)

    def word_history(self, char):
        """How people treated this last word elsewhere: same streamer, game, language, model and service.

        ``removed``: recordings in which a person took it away as invented. ``restored``: times a person
        kept it or brought it back. Both are 0 outside the automatic mode. An order of checks, no proof.
        """
        if not self.learned:
            return dict(removed=0, restored=0)
        return dict(removed=self.plan.removed.get(char, 0), restored=self.plan.restored.get(char, 0))

    def protects_word(self, start, end, char):
        """A person said on this recording that this is spoken here. Seconds on the recognition clock."""
        return self._spoken(start, end) or any(
            row["word"] == char and row["start"] < end+.3 and start < row["end"]+.3 for row in self.plan.kept)

    def _spoken(self, start, end):
        i = bisect_left(self.starts, end) - 1
        return i >= 0 and self.voice[i][1] > start

    def protect(self, finding, pcm):
        start, end = finding["start"], finding.get("evidence_end", finding["end"])
        if self._spoken(start, end):
            return True
        profile = self.plan.profile if self.learned else {}
        if finding["kind"] == "unsupported_tail":
            return (self.protects_word(start, end, finding["suffix"])
                    or profile.get("particles", {}).get(finding["suffix"], 0) >= 3)

        # Already supported by independent words and sustained music. When
        # the energy and prosody also fit speech, keep the ambiguous line.
        level = profile.get("level", {})
        peak = finding["acoustic"].get("peak_db")
        if level.get("count", 0) < 3 or peak is None or abs(level["median"]-peak) > 6:
            return False
        pitch = profile.get("pitch", {})
        if pitch.get("count", 0) < 3 or not self.pitch_budget:
            return True
        self.pitch_budget -= 1
        from ..recognition.recording_foreground import _frames
        center = (start + end) / 2
        change = _pitch_change(_frames(pcm, max(start, center-2), min(end, center+2)))
        return change is None or abs(change-pitch["median"]) <= 3
