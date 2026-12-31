"""Prepare a reader-owned document before transferring it to the GUI."""

from twobyteasr.projects.document_read import read_fields

from twobyteasr.projects.document_read import read_cues
import copy
import os
import time

def prepare(project, *, media_results=None, recovery_path=None, retained=False):
    def prepare_reader_state():
        if not retained and vars(project).get('_attachments_at_open'):
            from .recognition_evidence_store import verify_for_edit
            verify_for_edit(project)
        if media_results is not None:
            from ..media.media_availability import apply_availability
            from ..media.reference_identity import pins, checked_results
            apply_availability(project, checked_results(pins(project), media_results))
        if recovery_path is not None:
            from .project_recovery_inspection import inspect_recovery
            project._recovery_inspection = inspect_recovery(recovery_path, project)
        return project if retained else _prepare_document(project)

    owner = vars(project).get('_formal_owner')
    if retained or owner is None or owner.legacy or owner.snapshot is not None:
        return prepare_reader_state()
    # The disk reader still has exclusive ownership. Recovery and role/tail
    # migrations must be included before publishing the GUI's first handle.
    from dataclasses import replace
    from ..timeline.caption_revision import CaptionRevision
    with owner.reading():
        result = prepare_reader_state()
        runtime = vars(result)['_studio_state_runtime']
        store = result._prepared_open[4]
        # The fresh store is built last, after document migrations. It has
        # already captured *all* rows, without a prior revision to reuse.
        revision = store.persistence
        root = None
        if len(result.cues) >= 64 or (result.cues and os.getenv("TWOBYTE_UNIFIED_STUDIO")=="1"):
            from .studio_revisions import EDIT_JOURNAL_KEY, FrozenBlob, FrozenMap
            journal = (dict(revision.studio_state.items).get(EDIT_JOURNAL_KEY)
                       if isinstance(revision.studio_state, FrozenMap) else None)
            root = CaptionRevision.capture(result, frozen_cues=revision.cues,
                journal_blob=journal.data if isinstance(journal, FrozenBlob) else
                journal if owner.reader_journal and isinstance(journal, FrozenMap) else None)
        if root is not None:
            # The owner has exclusive access until the first frame. Prepare
            # the history here, while its decoded nodes are still available.
            from .edit_journal import KEY, compact_graph, well_formed
            history = result.studio_state.get(KEY)
            held = root.state_blobs.get(KEY, b'')           # bytes, or its nodes where a step is packed
            if well_formed(history) and (owner.reader_journal or not isinstance(held, bytes)
                                         or len(held) >= 256 * 1024):
                owner.prepared_history = (root, compact_graph(history))
            root.install(result)
            owner.reader_journal = False
            owner.know_evidence('root', root, result.asr_evidence)
            runtime.adopt_caption_root(result, root)
            if getattr(result,'_prepared_display_tail',None) is not None:
                _,plan=result._prepared_display_tail
                result._prepared_display_tail=(tail_key(result),plan)
            revision = replace(revision, cues=root.tree)
        else:
            owner.lend_reader_journal(result)
        owner.publish(revision)
        owner.know_evidence('pin', revision.asr_evidence, result.asr_evidence)
        return result


def _adopt_translation_texts(project):
    """A translation typed beside its record gets one now, as a step: older steps still find what they recorded."""
    from ..subtitle_rules import subtitle_translation as st
    from .edit_journal import changes as differences, note_step
    meta = project.generation_metadata
    held, texts = meta.get(st.RECORDS_KEY), meta.get(st.RENDER_KEY)
    if not st._valid_container(held) or not isinstance(texts, dict):
        return
    records = held['records']
    if all(str((records.get(key) or {}).get('text') or '') == str(text) for key, text in texts.items() if text):
        return
    if st.migrate(project):
        found = []
        differences(held, meta[st.RECORDS_KEY], ['generation_metadata', st.RECORDS_KEY], found)
        note_step(project, copy.deepcopy(found))


def _give_captions_their_translations(project):
    """As a step, like the above: the list showed these translations, exports and the translation window did not."""
    from ..subtitle_rules import subtitle_translation as st
    from ..timeline.studio_caption_timeline import _carry_translations, old_translations
    from .edit_journal import changes as differences, note_step
    missing = old_translations(project)
    if not missing:
        return False
    meta, keys = project.generation_metadata, (st.RENDER_KEY, st.RECORDS_KEY)
    before = {key: copy.deepcopy(meta[key]) for key in keys if key in meta}
    _carry_translations(project, missing)
    found = []
    for key, value in before.items():
        differences(value, meta[key], ['generation_metadata', key], found)
    note_step(project, copy.deepcopy(found))
    return True


def _prepare_document(project):
    from .subtitle_consistency import validate_project,SubtitleConsistencyError
    from ..timeline.studio_caption_timeline import ensure_independent_captions,recover_caption_words
    from ..timeline.caption_source_receipts import recover_caption_sources
    from ..recognition.speaker_roles import refresh_automatic_roles
    from .studio_project import speaker_track_preference
    from .studio_revisions import StudioRevisionStore
    from .studio_runtime_state import state_for
    started=time.perf_counter()
    if os.environ.get('TWOBYTE_UNIFIED_STUDIO')=='1' and project.media.path:
        from pathlib import Path
        source=Path(project.media.path)
        main=next((item for item in project.media_pool
                   if os.path.normcase(item.canonical_source)==os.path.normcase(str(source))),None)
        if (main is not None and not main.offline
                and ('has_video' not in main.video_metadata or 'has_audio' not in main.audio_metadata)
                and source.is_file()):
            # The reader still owns the project here. Never publish a partial
            # fingerprint and mutate that published baseline later on the GUI.
            from ..media.media_service import GLOBAL_MEDIA_SERVICE
            from .studio_project import hydrate_media_contract
            try:
                identity=GLOBAL_MEDIA_SERVICE.metadata(str(source)).to_dict()
            except (OSError,ValueError,RuntimeError):
                identity=None
            # Also for another film under the same name: the project opens with what is there, as it
            # always did, and the right film can be linked again in it.
            if identity is not None:
                hydrate_media_contract(project,identity,source_path=str(source),asset_id=main.asset_id)
    first=validate_project(project,stage='load')
    if not first.ok:raise SubtitleConsistencyError(first)
    migrated = ensure_independent_captions(project) or _give_captions_their_translations(project)
    recovered = recover_caption_sources(project)
    from .caption_canvas import fit_design_canvas
    migrated |= fit_design_canvas(project)      # the captions' canvas takes the picture's shape
    words=recover_caption_words(project,allow_realign=False)
    refresh_automatic_roles(project,speaker_track_preference())
    from ..subtitle_rules.current_issues import prepare_legacy_scopes
    prepare_legacy_scopes(project)
    from .edit_journal import KEY as journal_key, well_formed
    journal = project.studio_state.get(journal_key)
    # A saved editing step already owns its caption ends. Replanning it on
    # every reopening can shorten a manually moved caption by a frame or two.
    # Still plan a preview below, and migrate untouched older recordings once.
    has_steps = well_formed(journal) and bool(journal["nodes"])
    if not has_steps and project.generation_metadata.get('display_overlap_audit',{}).get('status') != 'user_undone':
        from ..subtitle_rules.display_timing import apply_project_editorial_handoffs
        from .edit_journal import changes as differences, note_step
        prior_handoffs = any(c.transform.get('display_handoff') for c in project.cues)
        ends = [(c.end_ms, dict(c.transform)) for c in project.cues]
        changes = apply_project_editorial_handoffs(project)
        moved = []
        for index, (cue, (end, transform)) in enumerate(zip(project.cues, ends)):
            differences(end, cue.end_ms, ['cues', index, 'end_ms'], moved)
            differences(transform, cue.transform, ['cues', index, 'transform'], moved)
        note_step(project, copy.deepcopy(moved))
        migrated |= prior_handoffs or any(pair['classification'] == 'editorial_handoff'
                                          for pair in changes['pairs_before'])
    final = validate_project(project, stage='load') if migrated or recovered or words else first
    if not final.ok:raise SubtitleConsistencyError(final)
    from ..subtitle_rules.subtitle_translation import prepare_context_dependencies
    _adopt_translation_texts(project)
    prepare_context_dependencies(project)
    if not project.generation_metadata.get('speaker_recovery') and project.report_path:
        from ..recognition.speaker_recovery import load_candidate_snapshot
        try:project.generation_metadata['speaker_recovery']=load_candidate_snapshot(project)
        except (OSError,ValueError,KeyError,TypeError) as exc:
            project.generation_metadata['speaker_recovery_error']=str(exc)
    runtime=state_for(project)
    # Translation readability used to run synchronously in the first-screen
    # summary, even though the QC engine itself already had a worker.
    from ..subtitle_rules.current_issues import current_issue_view
    current_issue_view(project)
    # The proofreader imports its suggestions on demand in existing_review.
    # The cache is keyed by the mutable span map. Publishing a caption root
    # replaces that map, so precomputing here loaded the entire pinyin lexicon
    # and retained stale spans which could never satisfy the identity check.
    owner = vars(project).get('_formal_owner')
    if owner is None or owner.legacy or len(project.cues) < 64:
        from ..glossary.recognition_review_import import prepare_existing_review
        prepare_existing_review(project)
    if project.generation_metadata.get('display_overlap_audit',{}).get('status') != 'user_undone':
        from ..subtitle_rules.display_timing import project_display_tail_plan
        project._prepared_display_tail=(tail_key(project), project_display_tail_plan(project))
    store=StudioRevisionStore(project,revision=runtime.revision)
    from ..caption_style.collision_layout import prepare_component_index
    prepare_component_index(project, store.render)
    project._prepared_open=(project.project_id,runtime.revision,final,words,store)
    project._prepared_open_ms=round((time.perf_counter()-started)*1000,3)
    return project

def prepared(project):
    value=getattr(project,'_prepared_open',None)
    runtime=getattr(project,'_studio_state_runtime',None)
    if value and value[:2]==(project.project_id,getattr(runtime,'revision',0)):
        return value
    return None


def tail_key(project):
    import marshal
    from .document_read import root_of,read_value
    root=root_of(project)
    bank=getattr(vars(project).get('_formal_owner'),'banks',{}).get('studio_state')
    if root is not None and (bank is None or not bank.structural_change()):
        light=vars(project).get('studio_state')
        if light is None and bank is None:light=marshal.loads(root.light)
        get=bank.peek if bank is not None else light.get
        # Comparing identity must not lend a writable archive to the UI.
        return (root.tree,id(vars(project).get("asr_evidence")),tuple((s.id,s.name,s.hidden) for s in project.speakers),
                marshal.dumps(get('subtitle_track_visibility',{})),tuple(get('locked_speakers',())))
    # Compare the actual inputs, not broad metadata revisions (opening the
    # same file updates view/bookkeeping revisions without changing a word).
    return (tuple((cue.id,cue.start_ms,cue.end_ms,cue.text,cue.speaker_id,marshal.dumps(cue.transform)) for cue in read_cues(project)),
        id(project.asr_evidence),
        marshal.dumps((read_fields(project, 'studio_state').get('caption_timeline') or {}).get('instances',{})),
        marshal.dumps(read_fields(project, 'studio_state').get('term_word_overrides',{})),
        tuple((speaker.id,speaker.name,speaker.hidden) for speaker in project.speakers),
        marshal.dumps(read_fields(project, 'studio_state').get('subtitle_track_visibility',{})),
        tuple(read_fields(project, 'studio_state').get('locked_speakers',())))
