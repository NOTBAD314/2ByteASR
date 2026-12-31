"""Read the published manuscript in slices, without borrowing the caption list."""
from __future__ import annotations

import hashlib
import marshal
from dataclasses import dataclass
from types import SimpleNamespace

from ..projects.document_read import published_root, read_fields, read_records_only
from ..projects.save_ownership import access
from ..projects.unified_document import attached
from ..subtitle_rules.current_issues import DECISIONS
from ..subtitle_rules.language_rules import project_language
from ..subtitle_rules.punctuation_style import protected_terms_of
from ..subtitle_rules.subtitle_translation import DONE, container_target, source_sha, status_of
from ..timeline.studio_edit_sequence import source_cue_id_of
from .subtitle_text_targets import TextTarget

STATES = {
    'pending': '待校对原文', 'automatic': '自动译文', 'outdated': '待更新译文', 'manual': '人工编辑', 'reviewed': '已校对',
    'blank': '留空', 'locked': '已锁定', 'protected': '其他保护项',
}
STALE = '工程、字幕或选区已变化。请重新预览，未采用旧结果。'


@dataclass(frozen=True, slots=True)
class Scope:
    layer: str = 'original'
    selected: frozenset | None = None
    start_ms: int = 0
    end_ms: int | None = None
    track: str | None = None
    language: str | None = None
    speaker: str | None = None
    state: str | None = None
    inherited_ids: frozenset | None = None
    translation_track: str | None = None
    generated_only: bool = False

    def __post_init__(self):
        if self.start_ms < 0 or (self.end_ms is not None and self.end_ms <= self.start_ms):
            raise ValueError('结束时间必须晚于开始时间。')
        if self.layer not in ('original', 'translation', 'both'):
            raise ValueError('请选择原文、译文或两者。')
        if self.inherited_ids is not None and not self.inherited_ids:
            raise ValueError('原查找范围内没有字幕，请重新选择或解除范围限制。')
        if self.selected is not None and not self.selected:
            raise ValueError('当前没有选中的字幕。')

    def matches(self, row):
        t = row.target
        return ((self.layer == 'both' or self.layer == t.layer)
                and (self.selected is None or t.cue_id in self.selected)
                and (self.inherited_ids is None or t.cue_id in self.inherited_ids)
                and (self.translation_track is None or t.layer == 'original' or t.track_id == self.translation_track)
                and (not self.generated_only or t.storage == 'translation')
                and row.end_ms > self.start_ms and (self.end_ms is None or row.start_ms < self.end_ms)
                and (self.track is None or self.track == t.track_id)
                and (self.language is None or self.language == t.language)
                and (self.speaker is None or self.speaker == row.speaker)
                and (self.state is None or self.state == row.state))


@dataclass(frozen=True, slots=True)
class Line:
    target: TextTarget
    text: str
    start_ms: int
    end_ms: int
    speaker: str
    state: str
    reason: str = ''


def selection(page):
    project = page.session.project
    with access(project):
        timeline = getattr(page, 'timeline', None)
        if getattr(timeline, 'active_subtitle_layer', '') == 'translation':
            ids = getattr(timeline, 'translation_selected_ids', ()) or ()
        else:
            ids = page.selected_cue_ids()
        if project.render_settings.get('_cue_domain') == 'timeline':
            return frozenset(ids)
        rows = read_records_only(project)
        exists = getattr(rows, 'get_by_id', None)
        if exists is None:
            exists = {r.id for r in rows}.__contains__
        return frozenset(key if exists(key) else source_cue_id_of(key) for key in ids)


def _locks(page, state):
    locked = set(state.get('locked_speakers') or ())
    locked.update(state.get('subtitle_track_locks') or ())
    locked.update(getattr(getattr(page, 'timeline', None), 'locked_speakers', None) or ())
    return frozenset(locked), frozenset(state.get('locked_cue_ids') or ())


def stamp(page):
    """Cheap while previewing. A fresh scan also guards mutable, unversioned rows on commit."""
    project = page.session.project
    if project is None:
        return None
    with access(project):
        runtime = vars(project).get('_studio_state_runtime')
        writer = attached(project)
        media = project.media
        return (id(project), project.project_id, getattr(runtime, 'revision', 0),
                id(published_root(project)), getattr(writer, 'head', None), getattr(page.session, 'generation', None),
                page.session.undo_stack.index(), str(getattr(page.session, 'project_path', '') or ''),
                media.path, media.fingerprint, media.duration_ms, _locks(page, read_fields(project, 'studio_state')))


def _plain(value):
    if isinstance(value, dict):
        return value
    if not value or getattr(value, 'items', None) == ():
        return {}
    from ..projects.studio_revisions import thaw_json
    return thaw_json(value)


def _source_identity(project, state, meta, root, rows):
    """Recheck media and recognition inputs even when old callers emit no revision.

    External evidence may be unopened. Do not load it or lend a published
    word bank just to compare two previews. If the owner hands out a mutable
    alias, a new preview must prove the actual contents of that alias.
    """
    attrs = vars(project)
    external = attrs.get('_external_asr')
    assets = tuple((a.asset_id, a.canonical_source, a.fingerprint, a.duration_ms) for a in project.media_pool)
    if external:
        evidence = ('external', str(external[0]), external[1])
    elif root is not None and 'asr_evidence' not in attrs['_formal_owner'].exposed:
        evidence = ('owned', id(attrs.get('asr_evidence')))
    else:
        from .studio_find_replace import _evidence_digest
        evidence = ('mutable', _evidence_digest(project, attrs.get('asr_evidence'), trust_rows=False))

    if root is not None:
        return assets, evidence
    # Legacy rows can change before a later slice has reached the worker.
    # Pin their text, order and ancestry at the start, not only at adoption.
    digest = hashlib.sha256()
    for row in rows:
        digest.update(marshal.dumps((row.id, row.speaker_id, row.start_ms, row.end_ms, row.text,
                                     row.original_text, tuple(row.evidence_refs), _plain(row.transform),
                                     _plain(row.appearance_override), getattr(row, 'locked', False)), 2))
    # A changed time in a word receipt or a changed previous owner may
    # produce exactly the same visible Line. Hash one record at a time.
    for bank, key, nested in ((state, 'caption_timeline', 'instances'),
                              (state, 'term_word_overrides', None), (state, 'cue_statuses', None),
                              (meta, 'translations', None), (meta, 'translation_records', 'records')):
        data = bank.get(key) or {}
        if nested:
            header = {k: v for k, v in data.items() if k != nested}
            digest.update(marshal.dumps(header, 2))
            data = data.get(nested) or {}
        digest.update(marshal.dumps((key, key in bank, len(data)), 2))
        for item in data.items():
            digest.update(marshal.dumps(item, 2))
    return assets, evidence, digest.digest()


class Manuscript:
    """GUI-only context. The worker receives tuples of Line and never a project or a lazy map."""

    def __init__(self, page, *, filters_only=False):
        p = self.project = page.session.project
        self.version = stamp(page)
        if not p or getattr(page, '_close_requested', False):
            raise ValueError('请先打开字幕工程。')
        with access(p):
            state = read_fields(p, 'studio_state')
            meta = read_fields(p, 'generation_metadata')
            self.terms = protected_terms_of(p)
            self.language = project_language(SimpleNamespace(generation_metadata=meta))
            self.imports = (meta.get('subtitle_imports') or {}).get('tracks', {})
            self.records = (meta.get('translation_records') or {}).get('records', {})
            self.translations = meta.get('translations') or {}
            self.target = container_target(p)
            self._lookup = None
            self._term_policy = None
            from ..subtitle_rules import subtitle_translation as st
            if not filters_only and st._has_term_configuration(meta):
                from ..glossary.translation_terms import freeze, policy_of
                from ..projects.document_read import EvidenceReadView
                view = EvidenceReadView(p)
                self._term_policy = freeze(policy_of(view))
                self._pairs = st.normalize_glossary(meta.get('translation_glossary', ()))
                self._source_language = st._translation_language(view, self._term_policy.value)
            self.manual = state.get('manual_caption_text') or {}
            self.done = state.get('review_confirmations') or {}
            self.statuses = state.get('cue_statuses') or {}
            self.decisions = state.get(DECISIONS) or {}
            self.review = (state.get('glossary_proofread_review') or {}).get('rows', {})
            self.receipts = (state.get('caption_timeline') or {}).get('instances', {})
            self.tracks, self.singles = _locks(page, state)
            self.rows = read_records_only(p)
            self.root = published_root(p)
            self.total = len(self.rows)
            self.names = {s.id: s.name for s in p.speakers}
            # Non-structural dictionaries can be edited in place without a new
            # published caption root. Snapshot their values, never their references.
            self.policy = None if filters_only else hashlib.sha256(marshal.dumps((
                self.manual, self.done, self.decisions, self.review, self.imports, self.language,
                self.names, self.target, self.terms, state.get('punctuation'), state.get('math_formulas'),
                meta.get('translation_terminology'), meta.get('translation_glossary'),
                self._term_policy.serialized if self._term_policy else None,
                p.render_settings.get('_cue_domain'), _source_identity(p, state, meta, self.root, self.rows)), 2)).digest()
            self.speakers = dict(self.names)
            self.languages = {self.language}
            self.track_names = dict(self.names)
            for track, info in self.imports.items():
                self.languages.add(str(info.get('language') or ''))
                self.track_names.setdefault(track, track)
            if self.records or self.translations:
                self.languages.add(self.target)
                self.track_names['translation-records:' + self.target] = '生成译文 · ' + self.target

    def current(self, page, scope=None):
        return (self.policy is not None and self.project is page.session.project
                and not getattr(page, '_close_requested', False)
                and stamp(page) == self.version
                and (scope is None or scope.selected is None or selection(page) == scope.selected))

    def _translation_issue(self, row, target, text, record):
        if status_of(record, row.text) != DONE or record.get('last_error'):
            return '译文待更新或失败，保留原记录'
        if record.get('source_context_identity'):
            neighbours = record.get('source_neighbours')
            if not isinstance(neighbours, dict):
                return '缺少邻句记录，请先复核译文'
            if neighbours:
                if self._lookup is None:
                    self._lookup = getattr(self.rows, 'get_by_id', None) or {c.id: c for c in self.rows}.get
                # Unlike an automatic retry, a batch changes provenance to manual.
                # Do not guess that a changed or deleted neighbour still means the same thing.
                for key, expected in neighbours.items():
                    other = self._lookup(key)
                    if other is None or source_sha(other.text) != expected:
                        return '译文依赖的邻句已变化'
        if self._term_policy:
            from ..glossary.translation_terms import effective_policy, relevant, validation_issues
            language = self._source_language
            policy = effective_policy(self._term_policy, self._pairs, language, target.language)
            terms = relevant(policy, language, target.language, row.text)
            if validation_issues(row.text, text, terms):
                return '译文术语待复核'
        return ''

    def _protection(self, row, target, text, ids, record=None, *, group=False):
        if (target.track_id in self.tracks or row.speaker_id in self.tracks
                or target.layer == 'translation' and 'translation' in self.tracks
                or getattr(row, 'locked', False) or not self.singles.isdisjoint(ids)):
            return 'locked', '字幕或轨道已锁定'
        if not text.strip() or record and record.get('cleared'):
            return 'blank', '保留手动清空的译文' if record and record.get('cleared') else '保留空白'
        if target.storage == 'translation':
            if group:
                return 'protected', '译文组需在双语编辑中处理'
            if not record or record.get('origin') != 'ai' or record.get('text') != text:
                return 'manual', '保留手动或旧版译文'
            if record.get('locked'):
                return 'locked', '译文已锁定'
            issue = self._translation_issue(row, target, text, record)
            if issue:
                return 'outdated', issue
        elif target.layer == 'translation':
            return 'manual', '保留导入的独立译文'
        if any(key in self.manual for key in ids):
            return 'manual', '保留人工编辑的字幕'
        for key in ids:
            if (self.done.get(key) or self.statuses.get(key) == 'done'
                    or self.decisions.get('reviewed:' + key)):
                return 'reviewed', '已人工校对'
        saved = self.review.get(target.key) if self.review else None
        saved = saved or {}
        if (saved.get('retained') or saved.get('dismissed')
                or any(x.get('reviewed') or x.get('applied') for x in saved.get('issues', ()))):
            return 'reviewed', '已处理校对建议'
        if target.storage == 'translation':
            return 'automatic', ''
        if row.original_text and row.text != row.original_text:
            return 'manual', '文稿已改动，保留现有文字'
        return 'pending', ''

    def _lines(self, row):
        speaker = row.speaker_id
        if speaker not in self.speakers:
            self.speakers[speaker] = self.track_names[speaker] = speaker
        info = self.imports.get(speaker)
        language = str(info.get('language') or '') if info else self.language
        role = info.get('role') if info else ''
        # Some existing projects store a translation as an independent row.
        # Match the document writer's lock identity even without import metadata.
        foreign = (role == 'translation' or row.id.endswith('#tr')
                   or _plain(row.transform).get('_language_materialized') == 'translation'
                   or (role == 'independent' and language and self.language
                       and language.split('-')[0] != self.language.split('-')[0]))
        target = TextTarget(row.id, 'translation' if foreign else 'original', language, speaker)
        source = source_cue_id_of(row.id)
        receipt = self.receipts.get(row.id) or self.receipts.get(source) or {}
        ids = {row.id, source, *(receipt.get('source_cue_ids') or ())}
        if receipt.get('source_cue_id'):
            ids.add(receipt['source_cue_id'])
        state, reason = self._protection(row, target, row.text, ids)
        yield Line(target, row.text, row.start_ms, row.end_ms, speaker, state, reason)
        record = self.records.get(row.id) or {}
        legacy = self.translations.get(row.id)
        appearance = _plain(row.appearance_override)
        group = appearance.get('translation_group') or {}
        if not record and not legacy and not group.get('text'):
            return
        lang = str(record.get('target') or self.target)
        t = TextTarget(row.id, 'translation', lang, 'translation-records:' + lang, 'translation')
        if lang not in self.languages or t.track_id not in self.track_names:
            self.languages.add(lang)
            self.track_names[t.track_id] = '生成译文 · ' + lang
        text = str(group.get('text') or legacy or record.get('text') or '')
        state, reason = self._protection(row, t, text, ids, record, group=bool(group))
        yield Line(t, text, row.start_ms, row.end_ms, speaker, state, reason)

    def blocks(self, size=256):
        items = []
        for i, row in enumerate(self.rows, 1):
            items.extend(self._lines(row))
            if i % size == 0:
                yield i, tuple(items)
                items.clear()
        if items:
            yield self.total, tuple(items)
