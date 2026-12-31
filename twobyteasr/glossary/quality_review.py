"""Adapt the proofreading page's live, grouped proposals without changing its edit policy."""
from types import SimpleNamespace

from ..subtitle_rules import listen_candidates as lc, listen_label_set
from ..subtitle_rules.review_suggestions import ReviewSuggestion, SuggestionOption
from .glossary_proofread import rewrite_text


def add_entry(menu, page):
    action = menu.addAction('字幕质量 · 智慧复核…')
    project, generation = page._live_project()[0], page._generation
    action.setEnabled(project is not None and not page.list.editing())
    action.triggered.connect(lambda: open_review(page) if generation == page._generation
                             and project is page._live_project()[0] else None)
    menu.addSeparator()


def open_review(page):
    from ..studio.quality_review_ui import QualityReview
    project, studio = page._live_project()
    if not project or page._live_stack() is None or page.list.editing() or listen_label_set.info(project):
        page._set_status('请先结束编辑并打开普通字幕工程')
        return
    dialog = QualityReview(ProofreadHost(page, project, studio), proof=True)
    from PySide6.QtCore import Qt
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.open()


class ProofreadHost:
    def __init__(self, page, project, studio):
        self.owner = page
        self.studio = studio
        self.timeline = getattr(studio, 'timeline', SimpleNamespace(locked_speakers=set()))
        self.undo_stack = page._live_stack()
        self._cue_lookup = {cue.id: cue for cue in project.cues}

    @property
    def project(self):
        return self.owner._live_project()[0]

    @property
    def generation(self):
        return self.owner._generation, self.owner._live_stack()

    def collect(self):
        page, project = self.owner, self.project
        self._cue_lookup = {cue.id: cue for cue in project.cues}
        visible = {page._rows[i]['target'].cue_id: page._rows[i] for i in page.list.visible
                   if page._rows[i]['target'].layer == 'original'}
        items = [item for item in lc.build(project).items
                 if (item['cue_id'] or item['evidence'].get('clock_cue_id')) in visible
                 and item['state'] == 'open']
        builder = None
        indexed = {(item['cue_id'], tuple(item['span'] or ())): item for item in items}
        for key, row in visible.items():
            if not row['issues']:
                continue
            for group in page._groups(row):
                if group['state'] == 'adopted' or group['reviewed'] or not group['parts']:
                    continue
                parts = [row['issues'][i] for i in group['parts']]
                if any(p.get('checked') or p.get('ignored') or p.get('stale') for p in parts):
                    continue
                start, end = group['span']
                item = indexed.get((key, (start, end)))
                if item is None:
                    if builder is None:
                        builder = lc._Builder(project)
                    cue = builder.by_id.get(key)
                    if not cue or cue.text != row['base']:
                        continue
                    word = cue.text[start:end]
                    draft = builder.add('suspect_word', cue, cue.low, cue.high, word, None,
                                        dict(action='none'), dict(code='suspect_word', params=dict(word=word)),
                                        {}, 3, 'proofread', whole=True)
                    item = builder.item(draft)
                    item['span'] = [start, end]
                    item['id'] += f':proof:{start}:{end}'
                    items.append(item)
                    indexed[key, (start, end)] = item
                ev = item['evidence']
                kinds = {part['kind'] for part in parts}
                if kinds & {'term', 'near', 'association', 'consistency'}:
                    ev['proof_label'] = '人名与术语'
                elif kinds & {'merge', 'stutter'}:
                    ev['proof_label'] = '疑似重字'
                else:
                    ev['proof_label'] = '校对建议'
                ev.setdefault('proposals', []).extend(
                    {k: p.get(k) for k in ('proposal_id', 'kind', 'original', 'replacement', 'reason', 'evidence')}
                    for p in parts)
                item['proof_key'] = row['cue_id']
                item.setdefault('groups', []).append((tuple(group['parts']), bool(group['options'])))
        for item in items:
            owner_id = item['cue_id'] or item['evidence']['clock_cue_id']
            item['proof_key'] = visible[owner_id]['cue_id']
        return items

    def choices(self, item):
        from ..studio.quality_review_ui import protected
        page = self.owner
        row = page._by_id.get(item['proof_key'])
        cue = self._cue_lookup.get(item['cue_id'])
        reason = protected(self, cue)
        if (reason or not row or row['base'] != item['text'] or page.list.editing()
                or getattr(self.studio, '_caption_draft', None) is not None):
            return [], reason or '字幕已变动或正在编辑'
        result = []
        for indexes, alternatives in item.get('groups', ()):
            for idx in indexes if alternatives else indexes[:1]:
                selected = (idx,) if alternatives else indexes
                if any(i >= len(row['issues']) for i in selected):
                    continue
                parts = [row['issues'][i] for i in selected]
                if any(p['kind'] == 'suspect' or p.get('checked') or p.get('stale') or p.get('ignored')
                       or p.get('reviewed') for p in parts):
                    continue
                value = rewrite_text(row['base'], parts, adopted=True)
                if not value.strip() or value == row['base']:
                    continue
                start, end = item['span']
                suffix = len(row['base'])-end
                option = SuggestionOption(value[start:len(value)-suffix], (item['evidence']['proof_label'],))
                mark = ReviewSuggestion(start, end, row['base'][start:end], (option,), str(idx))
                result.append((mark, 0, value))
        return result, '' if result else '请回原字幕核对'

    def commit(self, item, choice):
        if choice not in self.choices(item)[0]:
            return False
        self.owner._toggle_issue(item['proof_key'], int(choice[0].kind))
        return self.owner._by_id[item['proof_key']]['base'] == choice[2]

    def locate(self, item):
        key = item['proof_key']
        self.owner.list.current = key
        self.owner.list.ensure_visible(key)
        self.owner.list.setFocus()
        self.owner.list.update()

    def _undo_interactive(self):
        self.owner._undo()

    def _redo_interactive(self):
        self.owner._redo()

    def pause(self):
        self.owner._player.stop()
        if self.studio:
            self.studio._listen_check()._pause_main()
