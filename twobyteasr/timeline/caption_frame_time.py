"""Rational media-frame timing; cue endpoints remain untouched."""
from fractions import Fraction
import math
from functools import lru_cache, wraps


def caption_sample_transaction(method):
    """One observed frame owns cue selection and every visibility decision."""
    @wraps(method)
    def invoke(self,*args,**kwargs):
        previous=getattr(self,'_caption_tick_time_ms',None)
        sample=getattr(self,'_caption_sample_ms',None)
        if previous is not None or not callable(sample):return method(self,*args,**kwargs)
        self._caption_tick_time_ms=sample()
        try:return method(self,*args,**kwargs)
        finally:self._caption_tick_time_ms=previous
    return invoke


@lru_cache(maxsize=64)
def _rational_rate(value):
    return Fraction(str(value)).limit_denominator(100_100)


def project_frame_rate(project):
    source=str(getattr(getattr(project,'media',None),'path','')).replace('\\','/').casefold()
    for asset in getattr(project,'media_pool',()):
        if str(asset.canonical_source).replace('\\','/').casefold()==source:
            value=asset.video_metadata.get('fps')
            if isinstance(value,(int,float)) and math.isfinite(value) and value>0:
                return _rational_rate(value)
    value=getattr(project,'render_settings',{}).get('fps')
    if isinstance(value,(int,float)) and math.isfinite(value) and value>0:
        return _rational_rate(value)
    return None


@lru_cache(maxsize=256)
def observed_frame_ms(milliseconds, rate):
    """Recover a CFR frame from an observed PTS, including IPC decimal rounding.

    This is for discrete media observations, never an interpolated wall clock.
    """
    if rate is None:return milliseconds
    rate=_rational_rate(rate)
    index = round(Fraction(str(milliseconds)) * rate / 1000)
    exact = Fraction(index * 1000, 1) / rate
    # mpv's IPC timestamp is expressed in microseconds. Repair that rounding
    # only. A container average cannot move a VFR or offset picture to a
    # different side of a cue boundary.
    return exact if abs(float(exact) - float(milliseconds)) <= .0005001 else milliseconds


def observed_project_ms(segment, source_ms):
    """Inverse of media_edit_time.source_at for a specific retained instance.

    An edit cursor is integer milliseconds. A decoded frame is not. Keep its
    fractional offset through a speed change and never select a repeated
    instance by source position alone.
    """
    if segment is None or not segment.source_in_ms <= source_ms < segment.source_out_ms:
        return None
    offset = source_ms - segment.source_in_ms
    return segment.timeline_in_ms + offset * segment.duration_ms / segment.source_duration_ms


def first_frame_ms(milliseconds, rate):
    if rate is None:return milliseconds
    rate=_rational_rate(rate)
    index=math.ceil(Fraction(str(milliseconds))*rate/1000)
    return Fraction(index*1000,1)/rate


def ass_frame_ms(milliseconds, rate):
    """One shared endpoint mapping into ASS's centisecond timebase.

    The chosen centisecond lies after the preceding media frame and no later
    than the first eligible one. Both adjacent endpoints use this function.
    """
    return int(first_frame_ms(milliseconds,rate)/10)*10 if rate is not None else milliseconds
