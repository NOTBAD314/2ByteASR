"""Daily checks on the imported PSD, inside the running Studio."""
from __future__ import annotations


def _swing(document, record, part):
    """Compare keyed wind to still air on the same rig, away from the preview cache."""
    from ..puppet import clip_binding, engine_process, parameters, pose, store

    textures = [dict(id=t['id'], path=str(store.texture_path(t['sha256'])), sha256=t['sha256'])
                for t in document['textures']]
    channel = part.id + '.wind'
    quiet = parameters.without_channels(record, channel.__eq__)
    quiet = parameters.channels_keyed(quiet, 0, {channel: 0.})
    fps = clip_binding.frame_rate(record)
    last = round(1.1 * fps)
    with engine_process.start() as engine:
        engine.call('open', doc='wind', document=document, textures=textures)

        def tip(binding):
            frames = pose._poses(document, binding, fps, 0, last)
            sim = dict(key=clip_binding.performance_digest(binding), fps=fps, frame=last, poses=frames)
            sim['from'] = 0
            return engine.call('simulate', doc='wind', sim=sim)['nodes'][part.pins[-1]]

        a, b = tip(quiet), tip(record)
    return max(abs(x-y) for x, y in zip(a, b))


def run(page, output, check, wait, shot, seek):
    from PySide6.QtWidgets import QLabel
    from ..studio import timeline_puppet_acts, timeline_puppet_rows

    card = page.puppet_card
    session = card.session
    track, clip = page._selected_video_clip()
    stack = page.undo_stack
    before = stack.index()
    start = int(clip.timeline_in_ms)
    try:
        seek(page, start + 400)
        ms = session.source_ms()
        face = next(tile for tile in card.stage.tiles if tile.expression and tile.isVisible())
        face.click()
        wait(220)
        record = session.record()
        keys = [name for name, points in record.get('keys', {}).items()
                if name.startswith('param:') and any(row[0] == ms for row in points)]
        check('Auto-key records the face at the playhead', session.auto_key and bool(keys) and
              not record.get('acts') and stack.index() == before + 1, dict(ms=ms, keys=keys))
        rows = timeline_puppet_rows.of(page.timeline)
        if not rows.fold(track.id, clip.id):
            rows.toggle(track.id, clip.id)
        wait(200)
        shown = [part.id for part, _ in rows.rows(track.id) if part]
        check('No empty performance strip', bool(shown) and timeline_puppet_acts.ACTS.id not in shown, shown)
        shot('wind-auto-key')
        if stack.index() > before:
            stack.undo()
        seek(page, start)
        card.tabs.button(1).click()
        if not check('Rig tab open', wait(6000, lambda: card.rig_card.ready and card.rig_open)):
            return
        card.into_view(card.card.header)
        wait(300)
        summary = card.card.summary
        drawn, actual = QLabel.text(summary), summary.text()
        check('Rig header fits the complete layer count', summary.isVisible() and actual == drawn and
              str(len(session.document()['parts'])) in actual and card.rig_button.isVisible() and
              card.auto_key.isVisible(), dict(actual=actual, drawn=drawn, width=summary.width()))
        shot('wind-header', card.card)
        shot('wind-rig')
        part = next(p for p in session.parts() if p.kind == 'chain' and not p.baked and
                    not p.off and p.preset != 'breath')
        session.select(part.id)
        line = card.lines['wind']
        if not check('Wind diamond available', wait(3000, line.key.isVisible), part.id):
            return
        card.into_view(line)
        channel = part.id + '.wind'
        line.key.click()
        wait(100)
        line.spin.setValue(0)
        wait(100)
        seek(page, start + 800)
        line.spin.setValue(100)
        wait(250)
        record = session.record()
        points = record.get('keys', {}).get(channel, [])
        times = next(p.key_times for p in session.parts() if p.id == part.id)
        if not check('Wind keys on timeline', [p[1] for p in points] == [0., 1.] and
                     all(p[0] in times for p in points) and line.key.state == 'on', points):
            return
        shot('wind-keyed')
        shot('wind-control', line)
        distance = _swing(session.document(), record, part)
        check('Installed engine responds to wind', distance > .01, dict(max_delta_px=distance))
    finally:
        for _ in range(max(0, stack.index() - before)):
            stack.undo()
        page._video_clip_selected(track.id, clip.id)
        session.select(None)
        wait(200)
        check('Wind changes undone', stack.index() == before and session.clip().id == clip.id and
              not any(key.startswith('chain:') for key in session.record().get('keys', {})))
