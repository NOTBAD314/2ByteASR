"""What a regression case asks the application, one function per kind of check.

A check receives the case's ``input`` and returns a plain JSON value describing what the
application did. It never decides pass or fail: ``runner.compare`` does that against the
case's ``expect``. The product is imported inside each function so that this one file can be
pointed at any released source tree (see ``worker.py``).

``NotAvailable`` means that the tree has no such feature yet; it is neither a pass nor a fail.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace


class NotAvailable(Exception):
    """This version does not have the feature the case is about."""


CHECKS = {}


def check(name):
    def register(function):
        CHECKS[name] = function
        return function
    return register


def _attr(module, name):
    """``from module import name`` where an absent module or name is NotAvailable, not a failure."""
    import importlib
    try:
        return getattr(importlib.import_module(module), name)
    except ModuleNotFoundError as exc:
        if exc.name and module.startswith(exc.name):
            raise NotAvailable(f'{module} does not exist in this version') from exc
        raise
    except AttributeError as exc:
        raise NotAvailable(f'{module}.{name} does not exist in this version') from exc


def _app():
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _rows(rows):
    """Case rows are [start, end, text, speaker]; the speaker may be left out."""
    return [(float(row[0]), float(row[1]), str(row[2]), str(row[3]) if len(row) > 3 else 'S01') for row in rows]


# --- translation (#26, #28) ------------------------------------------------

class FixedReplies:
    """A text model whose answers are written down in the case: no network, no key.

    ``replies`` maps a source line to its answer, or to a list of answers used one attempt
    after another (the last one repeats). A line without an entry gets no answer.
    """
    provider_id = 'issue-regression'

    def __init__(self, replies, model='fixed-replies'):
        self.model = model
        self.replies = {key: list(value) if isinstance(value, list) else [value] for key, value in replies.items()}
        self.asked, self.requests = {}, []

    def concurrent_client(self):
        return self

    def _answer(self, text):
        answers = self.replies.get(text)
        if not answers:
            return None
        turn = self.asked.get(text, 0)
        self.asked[text] = turn + 1
        return answers[min(turn, len(answers) - 1)]

    def structured_complete(self, messages, schema, **_kwargs):
        body = json.loads(messages[-1]['content'])
        self.requests.append(body)
        items = [(line['id'], self._answer(line['text'])) for line in body['lines'] if line.get('translate')]
        return {'items': [{'id': key, 'translation': text} for key, text in items if text is not None]}

    def complete(self, messages, **_kwargs):
        """The plain numbered-line form used for Hy-MT models."""
        text = str(messages[-1]['content'])
        self.requests.append(text)
        body = text.split('\n\n', 1)[-1]
        rows = re.findall(r'^\[(\d+)\] (.*)$', body, re.MULTILINE) or [('', body.strip())]
        answers = [(number, self._answer(line)) for number, line in rows]
        return '\n'.join(f'[{number}] {answer}' if number else answer for number, answer in answers if answer is not None)


def _project(cues, language='', state=None):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    rows = [StudioCue(f'c{i}', i * 1000, i * 1000 + 900, text) for i, text in enumerate(cues)]
    project = SubtitleProject(media=StudioMedia(path='synthetic.mp4', duration_ms=600_000), cues=rows)
    if state:
        project.studio_state.update(state)
    if language:
        project.generation_metadata['language'] = {'code': language}
    return project


@check('translation.validate')
def translation_validate(data):
    """Would the app accept this answer for this caption?"""
    validate = _attr('twobyteasr.subtitle_rules.subtitle_translation', 'validate_translation')
    error = validate(data['source'], data['answer'], data.get('target', 'zh-Hans'), data.get('language', ''))
    return {'error': error or ''}


@check('translation.run')
def translation_run(data):
    """A whole translation run with fixed model answers: what reaches the subtitle file."""
    from twobyteasr.subtitle_rules import subtitle_translation as st
    project = _project(data['cues'], data.get('language', ''))
    provider = FixedReplies(data['replies'], data.get('model', 'fixed-replies'))
    target = data.get('target', 'zh-Hans')
    result = st.translate(project, None, provider, target=target, retry_wait=lambda _seconds: True)
    st.apply_translation_result(project, result)
    shown = project.generation_metadata.get('translations') or {}
    return {'translations': [str(shown.get(cue.id, '')) for cue in project.cues],
            'failed': {key: str(value) for key, value in sorted(result.failed.items())},
            'requests': len(provider.requests)}


class _Page(SimpleNamespace):
    """Only the workbench calls the translation dialog makes."""

    def __init__(self, project):
        from PySide6.QtGui import QUndoStack
        super().__init__(project=project, selected_cue_ids=lambda: [], undo_stack=QUndoStack(),
                         _cue_jump_order=list(project.cues),
                         _cue_jump_index={cue.id: index for index, cue in enumerate(project.cues)},
                         visited=[], statuses=[], _review_mode=False,
                         cue_model=SimpleNamespace(filter_status='all', row_for_cue_id=lambda _cue_id: -1))

    def _go_to_listed_cue(self, cue):
        self.visited.append(cue.id)

    def _activate_filter(self, status):
        self.cue_model.filter_status = status


def _shown(widget):
    return widget is not None and not widget.isHidden()


@check('translation.locate')
def translation_locate(data):
    """After a failed attempt, does the translation window still offer a way to the caption?

    ``steps`` happen before the window opens: translate / require (a glossary name that makes
    the old translations outdated) / fail / edit / reopen (save and load the project).
    """
    _attr('twobyteasr.studio.studio_translation_dialog', 'SubtitleTranslationDialog')
    _app()
    from twobyteasr.projects import studio_project
    from twobyteasr.studio.studio_translation_dialog import SubtitleTranslationDialog
    from twobyteasr.subtitle_rules import subtitle_translation as st
    project = _project(data['cues'], data.get('language', 'en'))

    def result(**values):
        return st.TranslationResult(target='zh-Hans', model='fixture', provider='fixture',
                                    sources={cue.id: cue.text for cue in project.cues}, **values)

    for step in data['steps']:
        kind = step['do']
        if kind == 'translate':
            done = result()
            for cue in project.cues:
                if cue.id in step['texts']:
                    done.translations[cue.id] = st.TranslatedItem(cue.id, step['texts'][cue.id], cue.text,
                                                                  st.source_sha(cue.text), '')
            st.apply_translation_result(project, done)
        elif kind == 'require':
            project.generation_metadata['translation_terminology'] = dict(
                enabled=True, selected_ids=['lib'], libraries=[dict(
                    id='lib', name='names', source_language='en', target_language='zh-Hans',
                    terms=[dict(source=step['source'], target=step['target'])])])
        elif kind == 'fail':
            st.apply_translation_result(project, result(failed=dict(step['reasons'])))
        elif kind == 'edit':
            next(cue for cue in project.cues if cue.id == step['id']).text = step['text']
        elif kind == 'reopen':
            with tempfile.TemporaryDirectory() as folder:
                path = studio_project.save_project(project, Path(folder) / 'case.2byteproj')
                project = studio_project.load_project(path)
        else:
            raise ValueError(f'unknown step {kind!r}')
    page = _Page(project)
    dialog = SubtitleTranslationDialog(page)
    try:
        button = getattr(dialog, 'locate_failed_button', None)
        if button is None:
            raise NotAvailable('this version has no locate button')
        visible = _shown(button) and _shown(getattr(dialog, 'failed_box', button))
        for _ in range(data.get('clicks', 0) if visible else 0):
            button.click()
        return {'button': visible, 'visited': page.visited}
    finally:
        dialog.deleteLater()


@check('translation.retranslate_one')
def translation_retranslate_one(data):
    """「重翻此句」 on one caption, the other way into the same translation."""
    retranslate = _attr('twobyteasr.studio.translation_actions', '_retranslate_single_cue')
    _app()
    from twobyteasr.subtitle_rules import subtitle_translation as st
    project = _project(data['cues'], data.get('language', 'en'))
    page = _Page(project)
    page.save_state = SimpleNamespace(setText=page.statuses.append)   # where the workbench shows short messages
    done = retranslate(page, data['id'], provider=FixedReplies(data['replies']), sync=True)
    words = ' '.join(page.statuses)
    return {'accepted': bool(done), 'last_message': page.statuses[-1] if page.statuses else '',
            # The interface is Chinese here, so a lower-case Latin word is a code such as number_mismatch.
            'shows_internal_code': bool(re.search(r'[a-z]{4,}', words)),
            'can_be_located_later': data['id'] in getattr(st, 'failed_translations', lambda *_a, **_k: {})(
                project, target='zh-Hans')}


# --- search and replace, punctuation (#27) ---------------------------------

@check('text.find')
def text_find(data):
    """What the batch-replace window would hit."""
    find = _attr('twobyteasr.studio.studio_text_tools', 'find_occurrences')
    project = _project([data['text']], data.get('language', ''))
    hits = find(project, ['c0'], data['needle'], data.get('replacement', ''), regex=bool(data.get('regex')))
    return {'hits': [hit.original for hit in hits]}


def _subtitle_cues(rows):
    from twobyteasr.recognition.transcript_data import SubtitleCue
    return [SubtitleCue(i, start, end, text, speaker=speaker) for i, (start, end, text, speaker) in enumerate(rows, 1)]


def _generated_project(rows, language, mode, folder):
    from twobyteasr.projects.studio_project import create_studio_outputs, load_project
    path = Path(folder) / 'case.2byteproj'
    for name in ('case.txt', 'case.srt'):
        (Path(folder) / name).write_text('', encoding='utf-8')
    metadata = {'language': {'code': language}} if language else {}
    if mode:
        metadata['subtitle_punctuation'] = {'mode': mode}
    create_studio_outputs(str(Path(folder) / 'case.wav'), _subtitle_cues(rows), txt_path=str(Path(folder) / 'case.txt'),
                          srt_path=str(Path(folder) / 'case.srt'), generation_metadata=metadata,
                          target_project_path=path)
    return load_project(path)


def _displayed(project):
    style_cues = _attr('twobyteasr.subtitle_rules.punctuation_style', 'style_cues')
    return [cue.text for cue in style_cues(project, project.cues)]


@check('punctuation.project')
def punctuation_project(data):
    """「添加标点」 chosen before recognition: what the workbench shows."""
    _attr('twobyteasr.subtitle_rules.punctuation_style', 'state_value')
    import subtitle_core  # noqa: F401  the facade must load before the output modules
    with tempfile.TemporaryDirectory() as folder:
        return {'lines': _displayed(_generated_project(_rows(data['rows']), data.get('language', ''), 'add', folder))}


@check('punctuation.outputs')
def punctuation_outputs(data):
    """「添加标点」 chosen before recognition: the lines of the written TXT."""
    import subtitle_core  # noqa: F401
    from twobyteasr.subtitle_rules.output import write_all_outputs_transactional
    with tempfile.TemporaryDirectory() as folder:
        txt, srt = Path(folder) / 'case.txt', Path(folder) / 'case.srt'
        try:
            write_all_outputs_transactional(_subtitle_cues(_rows(data['rows'])), str(txt), str(srt),
                                            punctuation_mode='add', include_speaker_tracks=False)
        except TypeError as exc:
            raise NotAvailable(str(exc)) from exc
        return {'lines': txt.read_text(encoding='utf-8').splitlines()}


@check('punctuation.workbench')
def punctuation_workbench(data):
    """「添加标点」 switched on later, in the workbench's style menu."""
    command = _attr('twobyteasr.studio.studio_punctuation', 'SetPunctuationStyleCommand')
    _app()
    from PySide6.QtGui import QUndoStack
    import subtitle_core  # noqa: F401
    with tempfile.TemporaryDirectory() as folder:
        project = _generated_project(_rows(data['rows']), data.get('language', ''), '', folder)
    stack = QUndoStack()
    stack.push(command(project, 'add'))
    return {'lines': _displayed(project)}


@check('punctuation.edit')
def punctuation_edit(data):
    """A generated project with added marks, then one ordinary edit: merge or split."""
    commands = 'twobyteasr.timeline.studio_commands'
    _app()
    from PySide6.QtGui import QUndoStack
    import subtitle_core  # noqa: F401
    with tempfile.TemporaryDirectory() as folder:
        project = _generated_project(_rows(data['rows']), data.get('language', ''), 'add', folder)
    stack, ids = QUndoStack(), [cue.id for cue in project.cues]
    if data['do'] == 'merge':
        stack.push(_attr(commands, 'merge_cues_command')(project, [ids[i] for i in data['cues']]))
    elif data['do'] == 'split':
        cue = project.cues[data['cue']]
        cut = data['at']
        stack.push(_attr(commands, 'split_cue_command')(project, cue.id, (cue.start_ms + cue.end_ms) // 2,
                                                        cue.text[:cut], cue.text[cut:]))
    else:
        raise ValueError(f"unknown edit {data['do']!r}")
    return {'lines': _displayed(project)}


# --- recognition output (#13, #14) -----------------------------------------

@check('sources.restore')
def sources_restore(data):
    """Putting the recognised characters back must leave every bracket in its own caption."""
    restore = _attr('twobyteasr.providers.asr_provider_snapshot', 'restore_source_text')
    import subtitle_core as core
    texts = data['texts']
    rows = [core.SpeechSegment(i, i * 3, i * 3 + 2, text, .8, [], speaker='S01') for i, text in enumerate(texts, 1)]
    cues = [core.SubtitleCue(i, i * 3, i * 3 + 2, core.content_exact(text) or text, speaker='S01')
            for i, text in enumerate(texts, 1)]
    restore(rows, cues)
    return {'texts': [cue.text for cue in cues]}


@check('sources.group_locally')
def sources_group_locally(data):
    """Recognised rows through the subtitle grouping that runs without an API key."""
    import subtitle_core as core
    activate = _attr('twobyteasr.recognition.run_context', 'activate_runtime_context')
    context = _attr('twobyteasr.recognition.run_context', 'RuntimeContext')()
    from twobyteasr.subtitle_rules import grouping
    context.task_language = context.requested_language = data.get('language', 'zh')
    rows = [core.SpeechSegment(i, float(row[0]), float(row[1]), row[2], .8, [], speaker='S01')
            for i, row in enumerate(data['rows'], 1)]
    with activate(context, legacy=core):
        try:
            cues = grouping.group_subtitles(rows, use_ai=False)
        except RuntimeError as exc:                     # the whole file then has no subtitles
            return {'lines': [], 'stopped': type(exc).__name__}
    return {'lines': [cue.text for cue in cues], 'stopped': ''}


@check('sources.usable')
def sources_usable(data):
    """Is this recogniser output speech at all? Placeholder tokens are not."""
    usable = _attr('twobyteasr.recognition.caption_arbitration', 'usable_transcript')
    return {'usable': bool(usable(data['text']))}


# --- other reported areas (#4, #6, #15) ------------------------------------

@check('script.convert')
def script_convert(data):
    convert = _attr('twobyteasr.subtitle_rules.chinese_script', 'convert_text')
    return {'text': convert(data['text'], data['script'])}


@check('math.caption')
def math_caption(data):
    caption = _attr('twobyteasr.subtitle_rules.math_text', 'caption_text')
    return {'text': caption(data['text'])}


@check('requirements.declares')
def requirements_declares(data):
    """Is the package named in the file that a source install uses?"""
    import subtitle_core
    path = Path(subtitle_core.__file__).with_name(data['file'])
    if not path.is_file():
        raise NotAvailable(f"{data['file']} does not exist in this version")
    names = {re.split(r'[\s<>=!~;\[]', line.strip(), maxsplit=1)[0].casefold().replace('_', '-')
             for line in path.read_text(encoding='utf-8-sig').splitlines() if line.strip() and line.strip()[0] not in '#-'}
    return {'declared': data['package'].casefold() in names}


@check('source.has_file')
def source_has_file(data):
    """A file that the program opens while running must be part of the source tree."""
    import subtitle_core
    root = Path(subtitle_core.__file__).parent
    if not (root / data['read_by']).is_file():
        raise NotAvailable(f"{data['read_by']} does not exist in this version")
    return {'present': (root / data['file']).is_file()}


def run_check(kind, data):
    """``{'status': 'ok'|'na'|'error', 'value'|'detail': …}``; a crash is a result, not an exception."""
    if kind not in CHECKS:
        raise KeyError(f'unknown check {kind!r}; known: {", ".join(sorted(CHECKS))}')
    try:
        return {'status': 'ok', 'value': CHECKS[kind](data)}
    except NotAvailable as exc:
        return {'status': 'na', 'detail': str(exc)}
    except ImportError as exc:
        # Before 0.8.2 these modules had other names. On the current source "na" is not a pass,
        # so a module that disappears is still noticed there.
        return {'status': 'na' if 'twobyteasr' in str(exc) else 'error', 'detail': f'{type(exc).__name__}: {exc}'}
    except Exception as exc:  # noqa: BLE001 - an old version may fail in any way
        return {'status': 'error', 'detail': f'{type(exc).__name__}: {str(exc)[:300]}'}
