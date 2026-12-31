"""What an export spent its time on, and what kept it from opening more lanes. For the log and for one line on the finished page.

The figures are the ones the frame loops measure anyway: how long a lane waited for a decoded picture, for Qt, for a caption, for
the card, and how long its encoder was at work. Nothing here changes how a film is exported.
"""
FULL = .7           # an encoder at work this much of the time is what the lane waits for
CLEAR = .3          # below this no single stage stands out


def _pick(shares):
    if shares.get('encode', 0) >= FULL:
        return 'encode'
    rest = {name: value for name, value in shares.items() if name != 'encode'}
    stage = max(rest, key=rest.get, default=None)
    if stage is None or rest[stage] < CLEAR:
        return 'encode' if shares.get('encode', 0) >= CLEAR else 'even'
    return stage


def of_lanes(stats, limited=()):
    """From the counters of ``pump_frames``, which add up the lanes."""
    lanes, seconds = max(1, int(stats.get('lanes') or 1)), float(stats.get('frames_seconds') or 0)
    if seconds <= 0:
        return None
    spent = {name: float(stats.get(key) or 0) for name, key in (
        ('decode', 'decode_wait'), ('paint', 'qt_wait_upload_seconds'), ('caption', 'caption_wait_upload_seconds'), ('card', 'card_wait'))}
    composers = lanes
    if not stats.get('independent'):        # one thread composes for all the lanes and counts everything it does
        composers, spent['card'] = 1, max(0., float(stats.get('compose_seconds') or 0) - sum(spent.values()))
    shares = dict(encode=round(float(stats.get('encode_seconds') or 0) / seconds / lanes, 3),
                  **{name: round(value / seconds / composers, 3) for name, value in spent.items()})
    judged = dict(shares)
    if stats.get('independent'):
        # The kernels take a few hundredths of a millisecond per picture. A lane that waits for them waits for the card's
        # decoders and encoders, which work side by side. A slow disk shows as waiting for decoded pictures alone.
        if judged['card'] * 2 >= judged['decode']:
            judged['codec'] = judged.pop('card') + judged.pop('decode')
    return dict(stage=_pick(judged), shares=shares, lanes=lanes, limited=list(limited))


def of_painter(timings):
    """From the counters of the processor's compositor (``video_export._compose_frames``), whatever encodes behind it."""
    whole = float(timings.get('wall_seconds') or 0)
    if whole <= 0:
        return None
    shares = {name: round(float(timings.get(key) or 0) / whole, 3) for name, key in (
        ('encode', 'producer_wait_seconds'), ('decode', 'decoder_read_seconds'), ('paint', 'canvas_and_paint_seconds'))}
    # This compositor waits for the encoder only while all of its three canvases are taken.
    stage = 'encode' if shares['encode'] >= CLEAR else _pick(shares)
    return dict(stage=stage, shares=shares, lanes=1, limited=[])


def limits(allowed, lanes):
    """The resources that kept the film from the lanes it was worth."""
    return [name for name in ('memory', 'card', 'load') if allowed.get(name, lanes + 1) <= lanes < allowed.get('film', lanes)]


def limit_text(names, lanes):
    """Why there are only so many lanes, or None. The first is the one a person can do most about."""
    from ..i18n import tr
    for name in names:
        if name == 'memory':
            return tr('可用内存较少，这次开 {count} 路。关掉其他软件再导出会更快。', count=lanes)
        if name == 'card':
            return tr('可用显存较少，这次开 {count} 路。', count=lanes)
        if name == 'load':
            return tr('显卡正被其他软件使用，这次开 {count} 路。', count=lanes)
    return None


def text(found):
    """One line for the finished page."""
    from ..i18n import tr
    if not found:
        return None
    stage = {'encode': tr('最花时间的一步：视频编码'), 'decode': tr('最花时间的一步：读取和解码素材'),
             'paint': tr('最花时间的一步：处理器绘制画面'), 'caption': tr('最花时间的一步：准备字幕图片'),
             'card': tr('最花时间的一步：显卡合成画面'), 'codec': tr('最花时间的一步：显卡解码和编码')}.get(found.get('stage')) or tr('解码、合成和编码花的时间差不多')
    retried = tr('中途出错，后来改用 {count} 路完成。', count=found['lanes']) if found.get('retried') else None
    return '\n'.join(line for line in (stage, retried or limit_text(found.get('limited') or (), found.get('lanes'))) if line)


def record(job, found, note=None):
    """``note`` writes to the log from a thread that does not know it (``current_export_log().note``)."""
    from .export_run_log import note_export
    if found:
        job.completion_metadata['export_bottleneck'] = found
        (note or note_export)('export_bottleneck', found)
