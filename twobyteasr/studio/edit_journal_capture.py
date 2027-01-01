"""Read only the rows and metadata entries owned by a caption undo command."""
from copy import deepcopy

from ..projects.document_read import read_cues, read_fields
from ..projects.studio_project import borrowed_record
from ..projects.save_ownership import access

REVIEW = 'glossary_proofread_review'


def review_copy(value, paths):
    """Isolate the rows a receipt can mutate before publishing a new review directory."""
    if not isinstance(value, dict) or not isinstance(value.get('rows'), dict):
        return deepcopy(value)
    touched = set()
    for path in paths:
        if len(path) < 4 or path[2] != 'rows':
            return deepcopy(value)
        touched.add(path[3])
    rows = value['rows'].copy()
    for key in touched & rows.keys():
        rows[key] = deepcopy(rows[key])
    return dict(value, rows=rows)


def scope(command):
    from ..timeline.studio_commands import SetCueFieldsCommand, BatchReplaceTextCommand, BatchTimingCommand, EditCueIntervalsCommand, SpliceCuesCommand
    # Only the clipboard command requires loading the clipboard implementation.
    PasteCaptionsCommand = None
    if type(command).__module__.endswith(".caption_copy_command"):
        from ..timeline.caption_copy_command import PasteCaptionsCommand
    from ..timeline.managed_caption_splice import ManagedSplice,ManagedIntervals
    from ..timeline.managed_caption_split import CaptionSplitCommand
    from ..timeline.studio_commands import SetCuesPresentationCommand
    cls = type(command)
    state, meta = 'studio_state','generation_metadata'
    paths = {(state,'current_issue_legacy_inputs')}
    own = getattr(command,'journal_scope',None)
    if own is not None:
        # The command names every caption row and field it touches; nothing is added for it.
        ids, fields = own()
        paths.update(fields)
        return set(ids), {path for path in paths if not any(path[:i] in paths for i in range(1,len(path)))}
    if cls.__module__.endswith('.source_selection'):
        from ..timeline.source_selection import SourceInsertCommand
        # First-track and primary-clock edits still use full capture.
        if (cls is SourceInsertCommand and command.caption_after is None
                and command.before[3] == command.after[3]):
            # Transaction validation also normalizes the media assets.
            paths.update({('media_pool',), ('video_tracks',), ('audio_tracks',), ('av_track_groups',)})
            return set(), paths
    if cls is SetCuesPresentationCommand and len(command.before) < 128:
        # This command edits only the named cues and the shared style tables.
        # Own the IDs before QUndoStack can merge and clear the incoming command.
        paths.update({('styles',), ('effects',), ('style_recipes',)})
        return set(command.before), paths
    if cls is SetCueFieldsCommand:
        ids = {command.source_cue_id}
    elif cls.__name__ == 'ManualTranslationCommand':
        ids = set()
        paths.update([(meta,'translations',command.cue_id),(meta,'translation_records','records',command.cue_id),
                      (meta,'translation_records','history')])
    elif cls in (BatchTimingCommand,EditCueIntervalsCommand,BatchReplaceTextCommand):
        ids = set(command.after)
        if cls is BatchReplaceTextCommand:
            ids.update(command.translation_values)
            if command.translation_values: paths.update([(meta,'translations'),(meta,'translation_records')])
            if command.review_receipt: paths.add((meta,'glossary_review_jobs'))
            if command.proofread_after:
                # A new round adds its header as well. In an existing round this
                # command replaces only the named records (including translations).
                if command.proofread_round:
                    paths.update((state, REVIEW, 'rows', key) for key in command.proofread_keys)
                else:
                    paths.add((state, REVIEW))
            if command.glossary_after is not None: paths.add(('glossary_ids',))
    elif cls in (ManagedSplice, ManagedIntervals, SpliceCuesCommand, PasteCaptionsCommand, CaptionSplitCommand):
        ids = command.ids if cls is not SpliceCuesCommand else {c.id for c in (*command._before_cues,*command._after_cues)}
        # 2026-12-07: a cut (CaptionSplitCommand) compared the whole project before and after,
        # 57 ms of a 142 ms cut on 340 captions. It changes its two rows and their own entries.
        translated = (any(command.caption_roots[1].metadata_patch.narrow[:2]) if cls is CaptionSplitCommand
                      else getattr(command,'_translation_states',None) is not None)
        # 2026-12-08: a split copied both whole translation banks before and after, 0.8 s on
        # 10,000 translated captions. It writes its two captions' entries, added below for every
        # command; only the first records of an old text-only project touch the rest.
        if translated and not (cls is CaptionSplitCommand and not command.caption_roots[1].metadata_patch.creates_records):
            paths.update([(meta,'translations'),(meta,'translation_records')])
        elif translated and cls is CaptionSplitCommand or getattr(command,'translation_history',False):
            paths.add((meta,'translation_records','history'))
        if cls is PasteCaptionsCommand:
            if command.first_timeline is not None:
                paths.update([("render_settings", "_cue_domain"), (state, "caption_timeline")])
            for key in command.recipes: paths.add(('style_recipes',key))
            for key in ('styles','speakers'):
                if getattr(command,key): paths.add((key,))
            for key in command.tracks: paths.add((meta,'subtitle_imports','tracks',key))
            for key in command.sources: paths.add((meta,'subtitle_imports','cues',key))
        for key in ids:
            paths.update([(meta,'translations',key),(meta,'translation_records','records',key)])
    else:
        return None
    for key in ids:
        paths.update([(state,'manual_caption_text',key),(state,'term_word_overrides',key),(state,'caption_timeline','instances',key)])
    return ids, {path for path in paths if not any(path[:i] in paths for i in range(1,len(path)))}


def capture(project, spec, before=None):
    ids, paths = spec
    with access(project):
        rows = read_cues(project)
        tree = getattr(rows,'tree',None)
        if tree is None:
            # Compatibility lists can be mutated in place. The runtime's
            # canonical map is replaced on structural edits.
            runtime = vars(project).get('_studio_state_runtime')
            token = getattr(runtime,'_canonical_objects',None)
            previous = vars(project).get('_journal_row_positions')
            if previous and previous[0] is rows and previous[1] is token and len(rows)==previous[2]:
                positions = previous[3]
            else:
                positions = {c.id:i for i,c in enumerate(rows)}
                project._journal_row_positions = (rows,token,len(rows),positions)
            picked = {key:(positions[key],deepcopy(borrowed_record(rows[positions[key]]))) for key in ids if key in positions}
            if (place := vars(project).get('_review_row')) is not None:
                key, rank = place
                if (len(rows) != 1 or set(picked) != {key} or not before or before[0][key][0] != rank):
                    raise ValueError('字幕位置已变化')
                picked[key] = rank, picked[key][1]
        else:
            picked = {}
            for key in ids:
                row = tree.get_by_id(key)
                if row is not None:
                    rank = tree.original_ranks[key] if tree.original_ranks is not None else tree.row_number(key)
                    picked[key] = (rank,row.to_dict())
        fields = {}
        # Before records stop at the first absent parent. Capture that exact
        # parent on redo, preserving any newly created container headers.
        for path in sorted(paths if before is None else before[1]):
            value = read_fields(project,path[0]) if len(path)>1 else getattr(project,path[0])
            actual = path[:1]
            for part in path[1:]:
                actual += (part,)
                if part not in value:
                    fields[actual] = []
                    break
                value = value[part]
            else:
                fields[actual] = [deepcopy(borrowed_record(value))]
        return picked, fields


def delta(before, after, changes):
    rows,fields = before
    new,values = after
    result = []
    for key in sorted(rows.keys()-new.keys(),key=lambda k:-rows[k][0]):
        rank,old=rows[key]
        result.append([['cues'],[old],[],rank])
    for key in sorted(new.keys()-rows.keys(),key=lambda k:new[k][0]):
        rank,value=new[key]
        result.append([['cues'],[],[value],rank])
    for key in rows.keys() & new.keys():
        changes(rows[key][1],new[key][1],['cues',new[key][0]],result)
    for path,old in fields.items():
        value = values.get(path,[])
        if old and value: changes(old[0],value[0],list(path),result)
        elif old!=value: result.append([list(path),old,value])
    return result
