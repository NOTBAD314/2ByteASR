"""Bounded local evidence requests. Workers receive immutable refs and an isolated snapshot, never a page."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from .studio_host_audio import file_stamp


def media_stamp(cards):
    paths = {ref.path for c in cards for ref in (c.original, c.mix, c.separated, *c.frames)
             if ref is not None and ref.path}
    found = {}
    for name in paths:
        try:
            found[name] = file_stamp(name)
        except OSError:
            found[name] = None
    return found


def audio(ref, token):
    """Finite, mono, 16 kHz. Keep the selected stream and the half-open interval on the original clock."""
    import numpy as np

    token.raise_if_cancelled()
    if not 0 <= ref.start_ms < ref.end_ms <= ref.start_ms + 30_000:
        raise ValueError("invalid audition range")
    if ref.channel is not None:
        pcm = ref.pcm()
        rate = ref.sample_rate
        if rate != 16000:
            if not 8000 <= rate <= 192000:
                raise ValueError("unsupported sample rate")
            pcm = np.interp(np.arange(round(len(pcm) * 16000 / rate)) * rate / 16000, np.arange(len(pcm)), pcm)
    else:
        from ..recognition.live_media import read_window

        path = Path(ref.path)
        selection = None
        if ref.home_clock:
            selection = {"audio_stream": ref.stream, "audio_stream_index": ref.home_stream_index}
        result = read_window(path, path.stat().st_size, 16 * ref.start_ms, 16 * (ref.end_ms - ref.start_ms),
                             audio_index=ref.stream or 0, home_selection=selection,
                             cancelled=lambda: token.is_cancelled)
        if result.damaged_tail:
            raise ValueError("damaged audio")
        pcm = result.pcm
    token.raise_if_cancelled()
    if (pcm.ndim != 1 or not len(pcm) or len(pcm) > 16 * (ref.end_ms - ref.start_ms) + 16
            or not np.isfinite(pcm).all()):
        raise ValueError("invalid PCM")
    return np.asarray(pcm, dtype=np.float32)


def picture(ref, token):
    from .director_frames import frame_image

    frame = frame_image(ref.path, ref.at_ms, token)
    if frame is None:
        raise ValueError("no frame at this timestamp")
    return frame.convert("RGB")


def read_picture(ref, token):
    from ..recognition.visual_glossary_bridge import analyze_with_glossary

    if ref.channel is not None or not 0 <= ref.start_ms < ref.end_ms <= ref.start_ms + 30000:
        raise ValueError("invalid OCR range")
    _, visual = analyze_with_glossary(ref.path, start_ms=ref.start_ms, end_ms=ref.end_ms,
                                      keyframe_ms=400, cancelled=lambda: token.is_cancelled)
    if visual.status != "ok":
        raise ValueError("OCR unavailable")
    return visual


def split(project, card, token):
    """Use solo samples only to identify the two workers' outputs. Do not transcribe or modify either lane."""
    import numpy as np

    from ..recognition.nextgen_delivery import _original_clock, _regions
    from ..recognition.overlap_separation import SepFormer, WindowEvidence, OverlapWindow, _assign

    ref = card.original
    a, b, other = card.overlap
    if not ref.start_ms <= a < b <= ref.end_ms or b - a > 20000:
        raise ValueError("invalid overlap")
    # The project's existing solo extractor is in project time. Never use its intervals
    # against a different recording, audio track, or an edited clock.
    if Path(ref.path).resolve() != Path(project.media.path).resolve() or not _original_clock(project):
        raise ValueError("no reliable original solo clock")
    samples, _, _ = _regions(project)
    labels = tuple(sorted((card.speaker_id, other)))
    anchors = {}
    for label in labels:
        pieces = [audio(replace(ref, start_ms=round(s["start"] * 1000), end_ms=round(s["end"] * 1000)), token)
                  for s in samples if s["speaker"] == label]
        if not pieces:
            raise ValueError("no solo sample")
        anchors[label] = np.concatenate(pieces)
    mix = audio(replace(ref, start_ms=a, end_ms=b), token)
    rms = float(np.sqrt(np.mean(np.square(mix, dtype=np.float64))))
    if len(mix) != (b-a)*16 or rms < .003:
        raise ValueError("missing audio")
    backend = SepFormer.local(cancellation_token=token)
    sources = backend.separate(mix.copy(), 16000, speakers=labels, anchors=anchors)
    token.raise_if_cancelled()
    window = OverlapWindow(a / 1000, b / 1000, labels, 1., rms)
    speakers = _assign(sources, window, anchors, backend.embedder, 16000)
    if not speakers:
        raise ValueError("ambiguous speaker")
    return WindowEvidence(window, (), speakers=speakers, _samples=(mix, *sources.tracks))


MODELS = {"sensevoice": "SenseVoice", "qwen_local": "Qwen3-ASR", "whisper_turbo": "Whisper Turbo",
          "funasr_nano": "Fun-ASR Nano", "firered": "FireRed", "paraformer": "Paraformer",
          "haas_ja": "Haas-ja", "cohere_transcribe": "Cohere", "cohere_transcribe_nano": "Cohere Nano"}


def local_transcript(ref, backend, project, token):
    """A new local-only context, no queue, no configured cloud fallback and no padding into neighbours."""
    if backend not in MODELS:
        raise ValueError("non-local backend")
    from ..recognition import asr
    from ..recognition.run_context import RuntimeContext, local_runtime_context
    from ..subtitle_rules.chinese_script import for_project
    from ..subtitle_rules.segmentation_profiles import project_language_tag

    pcm = audio(ref, token)
    duration = len(pcm) / 16000
    peak = max(1., float(abs(pcm).max()) / .98)
    pcm = pcm / peak
    context = RuntimeContext(requested_language=project_language_tag(project) or "auto", cancellation_token=token)
    with TemporaryDirectory(prefix="evidence-listen-") as folder, local_runtime_context(context):
        path = str(Path(folder) / "interval.wav")
        context.media_path = path
        asr.write_pcm16_wav(path, pcm)
        token.raise_if_cancelled()
        rows = asr.transcribe_primary_reference(backend, path, [{"start": 0., "end": duration}], pcm, duration)
        parts = [str(row.get("text") or "").strip() for row in rows]
    token.raise_if_cancelled()
    text = for_project(asr._join_word_texts(parts), project).strip()
    if not text:
        raise ValueError("no transcript")
    return text
