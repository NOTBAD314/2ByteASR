"""Restore legacy system-hidden captions against the known recording only."""

KEY = "set_aside_edits"


def before_system_ignore(project, state, label):
    """The film may have been cut after 0.9 hid ``label``, and 0.9 kept no note of that: its saved
    captions still have the times of the film they were recognized on. Compare that film with V1 and
    note the difference, as a cut does today; ``set_aside_captions`` then takes them along.

    Only where V1 is that recording with parts taken out, closed up: there the captions on the
    timeline have moved with it too. Any other arrangement leaves the saved times as they are."""
    from .captions_put_aside import FILM, film_of
    from ..timeline.studio_caption_timeline import KEY as TIMELINE, independent_captions
    from ..timeline.studio_edit_sequence import EditSequence, sequence_of
    from ..projects.studio_project import _normalized_media_source
    # A known snapshot takes priority. Without enough evidence retain
    # the stored time; a full-recording estimate would misplace it.
    if not independent_captions(project) or label in (state.get(FILM) or {}):
        return
    state[FILM] = {**(state.get(FILM) or {}), label: film_of(project)}
    if KEY in project.studio_state:
        return
    now = sequence_of(project)
    if not _parts_of_one_film(now):
        return
    path = _normalized_media_source(now.segments[0].source_path)
    before = None
    receipts = (project.studio_state.get(TIMELINE) or {}).get('instances') or {}
    known = [receipts.get(row['id']) for row in state['cue_cache'][label]]
    if any(known):
        # Hidden later, from a film with its own caption times: these say where in the recording it was.
        if not all(receipt and receipt.get('source_start_ms') == row['start_ms']
                   and _normalized_media_source(receipt.get('source_path') or '') == path
                   for receipt, row in zip(known, state['cue_cache'][label])):
            return
    elif recognized := project.generation_metadata.get('timeline_recognition'):
        # Recognized on the timeline as it was arranged then. One of a range says nothing about the others.
        if 'range_ms' in recognized or not recognized.get('sequence'):
            return
        before = EditSequence.from_dict(recognized['sequence'], media=project.media)
        if not _parts_of_one_film(before) or _normalized_media_source(before.segments[0].source_path) != path:
            return
    elif _normalized_media_source(project.media.path) != path:
        return
    if before is None:
        if now.is_linear_source():
            return
        end = max(project.media.duration_ms, *(row["end_ms"] for row in state["cue_cache"][label]),
                  *(part.source_out_ms for part in now.segments))
        earlier = [[now.segments[0].source_path, 0, end, 0, end]]
    else:
        earlier = [[part.source_path or before.source_path, part.source_in_ms, part.source_out_ms,
                    part.timeline_in_ms, part.timeline_out_ms] for part in before.segments]
    state[FILM][label] = earlier


def _parts_of_one_film(sequence):
    """Whether these are parts of one recording in their order, at its speed and without a gap."""
    rows, at, source = sequence.segments, 0, 0
    for row in rows:
        if (row.source_path != rows[0].source_path or row.timeline_in_ms != at or row.source_in_ms < source
                or row.source_out_ms - row.source_in_ms != row.timeline_out_ms - row.timeline_in_ms):
            return False
        at, source = row.timeline_out_ms, row.source_out_ms
    return bool(rows)
