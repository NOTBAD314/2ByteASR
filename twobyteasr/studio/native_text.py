"""Plain human edits only. Translation, correction and marked text keep their own semantics."""
from types import SimpleNamespace

from ..projects.document_read import read_value
from ..projects.save_ownership import access
from ..projects.unified_document import attached
from ..storage.atomic_files import whole_characters
from ..timeline.caption_locks import locked_ids
from ..timeline.managed_caption_fields import managed_root
from ..timeline.studio_commands import MutationOrigin


def submit(controller, cue, value, label):
    """True: written. False: refused, and the page says why. None: not a case for this way, the ordinary command has to do it."""
    project=controller.session.project
    stack=controller.session.undo_stack
    session=attached(project)
    if session is None or not hasattr(stack,'submit_native') or stack.recording or stack.macro_depth:
        return None
    if not session.anchor or session.broken:
        return None
    value=whole_characters(value)
    if not value.strip() or value==cue.text or '\x00' in value:
        return None
    if locked_ids(project,controller.page,{cue.id}):
        return False
    from ..subtitle_rules.punctuation_style import punctuation_epoch
    from ..subtitle_rules.current_issues import legacy_review_inputs,LEGACY_INPUTS
    from ..subtitle_rules.subtitle_translation import read_records
    from ..caption_style.text_marks import remapped_override
    with access(project):
        root=managed_root(project)
        if root is None or cue.id.endswith('#tr') or cue.transform.get('_language_materialized')=='translation':
            return None
        if not cue.original_text:       # its first words also become its first text, which this receipt does not hold
            return None
        layer=cue.appearance_override or {}
        if (layer.get('translation_group') or layer.get('text_marks')
                or (layer.get('original') or {}).get('text_marks') or remapped_override(cue,value)!=layer):
            return None
        keys=(cue.id,cue.id.split('#')[0])
        maps=(read_value(project,'generation_metadata','translations'),read_records(project),
              read_value(project,'studio_state','term_word_overrides'))
        if any(k in group for k in keys for group in maps if group):
            return None
        if legacy_review_inputs(project) and LEGACY_INPUTS not in project.studio_state:
            return None
        # Handoffs can adjust the neighbour's end, which a single-row
        # receipt cannot describe. Keep that coordinated command intact.
        if (cue.transform.get('display_handoff') or any(x.id!=cue.id for x in
                root.tree.query_range(max(0, cue.start_ms-200), cue.end_ms+200))):
            return None
        epoch=punctuation_epoch(project.studio_state)
    command=dict(op='manual_text',id='cue:'+cue.id,text=value,original=cue.text,epoch=epoch)
    try:
        return stack.submit_native(session, command, label) or None
    except ValueError as exc:
        controller.page.save_state.setText(str(exc))
        return False


def note(command):
    return SimpleNamespace(cue_id=command['id'][4:],origin=MutationOrigin.USER_EDIT,
        before={'text':command['original']},after={'text':command['text']},learning_meta=None)


def publish(project,patch):
    from ..projects.studio_project import StudioCue
    from ..timeline.managed_caption_fields import commit_fields
    from ..timeline.studio_commands import _field_domains
    if len(patch['rows'])!=1:
        raise ValueError('Unrecognized text transaction')
    key,old,new=patch['rows'][0]
    with access(project):
        root=managed_root(project)
        if root is None:
            raise ValueError('No current caption revision')
        row=root.tree.get_by_id(old['id'])
        if (row is None or key!='cue:'+row.id or row.text!=old['text'] or
                (row.start_ms,row.end_ms)!=(old['start_ms'],old['end_ms'])):
            raise ValueError('Caption changed outside the active revision')
        cue=StudioCue(**{k:v for k,v in new.items() if not k.startswith('_')})
        manual=dict(read_value(project,'studio_state','manual_caption_text') or {})
        if new['_manual'] is None:
            manual.pop(cue.id,None)
        else:
            manual[cue.id]=new['_manual']
        commit_fields(project,root,cue,'fields',action_id='native_manual_text',
                      dirty=_field_domains({'text'}),state={'manual_caption_text':manual
                      if manual or new['_manual_container'] else None})
