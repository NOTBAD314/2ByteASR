"""Isolated queue tests. Execute actual methods without loading Qt, settings or a project."""
import ast
import copy
from pathlib import Path
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import Mock


def methods(name, names):
    source = Path(__file__).resolve().parents[1] / 'twobyteasr' / name
    tree = ast.parse(source.read_text('utf-8-sig'))
    functions = [f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and f.name in names]
    assert sorted(f.name for f in functions) == sorted(names)
    return functions


def load_page():
    funcs = methods('glossary/glossary_proofread.py', {
        '_run', '_queue', '_cancel_worker', '_cancel_queued_ai', '_cancel_run', '_retry_failed_review'})
    env = dict(tr=lambda x, **kw: x, join_text=lambda x: str(x), responsive_background=lambda _: None)
    run = next(f for f in funcs if f.name == '_run')
    finish = next(f for f in run.body if getattr(f, 'name', '') == 'finished')
    exec(compile(ast.Module(funcs + [finish], []), '<review>', 'exec'), env)
    page = type('Page', (), {f.name: env[f.name] for f in funcs})()
    env['self'] = page
    page._generation = 1
    page._worker = env['worker'] = Mock()
    page._worker.isRunning.return_value = True
    page._worker_ai = False
    page._worker_scope_all = False
    page._queued = None
    page._after_local_match = None
    page.ai_stand_in = object()
    page._live_project = Mock(return_value=(Obj(project_id='same'), None))
    page._set_busy = page._set_status = page.ai_progress_bar = Mock()
    page._failed_review_targets = {'failed', 'gone'}
    page._by_id = {'failed': {}, 'ok': {}}
    return page, env['finished']


class TestOfflineReview(unittest.TestCase):
    def test_retry_alone(self):
        p, finish = load_page()
        p._retry_failed_review()
        p._run = Mock()
        finish()
        self.assertEqual(p._run.call_args.args, (True, {'failed'}))
        self.assertTrue(p._run.call_args.kwargs.get('retry_failed'))

    def test_local_does_not_expand_ai(self):
        for local in ({'ok'}, None):
            with self.subTest(local=local):
                p, finish = load_page()
                p._retry_failed_review()
                p._run(False, local)
                p._run = Mock()
                finish()
                self.assertEqual([c.args for c in p._run.call_args_list],
                                 [(True, {'failed'}), (False, local)])

    def test_same_id_new_document(self):
        p, finish = load_page()
        p._retry_failed_review()
        p._live_project.return_value = (Obj(project_id='same'), None)
        p._run = Mock()
        finish()
        p._run.assert_not_called()

    def test_cancel_keeps_local(self):
        p, finish = load_page()
        p._retry_failed_review()
        p._run(False, {'ok'})
        p._cancel_run()
        p._run = Mock()
        finish()
        p._run.assert_called_once_with(False, {'ok'})

    def test_cancel_running(self):
        p, finish = load_page()
        p._worker_ai = True
        w = p._worker
        p._cancel_run()
        w.token.cancel.assert_called_once()
        self.assertEqual(p.ai_review_outcome, 'cancelled')
        self.assertEqual(p._generation, 2)
        p._run = Mock()
        finish()
        p._run.assert_not_called()

    def test_preexisting_local_and_second_rematch(self):
        p, finish = load_page()
        p._run(False, {'first'})
        p._retry_failed_review()
        p._run(False, {'ok'})
        p._run = Mock()
        finish()
        self.assertEqual([c.args for c in p._run.call_args_list],
                         [(True, {'failed'}), (False, {'first', 'ok'})])

    def test_local_only(self):
        p, finish = load_page()
        p._run(False, {'ok'})
        p._run(False, {'first'})
        p._run = Mock()
        finish()
        p._run.assert_called_once_with(False, {'ok', 'first'})

    def test_absent_failed_rows(self):
        p, finish = load_page()
        p._by_id.clear()
        p._retry_failed_review()
        p._run = Mock()
        finish()
        p._run.assert_not_called()

    def test_explicit_full_review_stays_full(self):
        p, finish = load_page()
        p._run(True)
        p._run = Mock()
        finish()
        self.assertEqual(p._run.call_args.args, (True, None))
        self.assertFalse(p._run.call_args.kwargs.get('retry_failed'))

    def test_retry_does_not_resend_sentence_pass(self):
        run, = methods('glossary/glossary_proofread.py', {'_run'})
        block, = [n for n in run.body if isinstance(n, ast.If)
                  and any(isinstance(x, ast.ImportFrom) and x.module == 'proofread_moves' for x in n.body)]
        for ai, retry, expected in [(True, False, True), (True, True, False), (False, False, False)]:
            env = dict(use_ai=ai, retry_failed=retry)
            self.assertEqual(eval(compile(ast.Expression(block.test), '<request>', 'eval'), env), expected)

    def test_worker_request_scope_and_late_result(self):
        # Supply in-memory module imports to the original _run method.
        for mode in ('accept', 'cancel', 'switch'):
            with self.subTest(mode=mode):
                p, _ = load_page()
                p._worker = None
                p._window = Obj()
                p._project_path = 'synthetic'
                p._selected_ids = lambda: ()
                p._empty_source_notice = ''
                p._library_ids = ()
                p._snapshot = Obj(libraries=['fake'], digest='stable')
                p._cue_versions = {}
                p._active_choices = p._effective_edit_policy = lambda: {}
                p._text_entries = lambda project: [Obj(key=k, text=k) for k in p._by_id]
                p._show_result = Mock(return_value=1)
                worker = Mock(lines=())
                worker.token.is_cancelled = False
                fake = Obj(RUNTIME_SETTINGS={}, policy_of=lambda p: {},
                           review_context_versions=lambda *a: {},
                           review_state=lambda p: {'round_id': 'round'},
                           review_project=lambda *a: Obj(), translation_revisions=lambda p: {},
                           request_lines=Mock(return_value=['unexpected']))
                env = p._run.__globals__
                env.update(copy=copy, prefer_spellings=lambda *a: None,
                           _review_copy=copy.copy, _ReviewThread=Mock(return_value=worker),
                           _window_first=lambda f: f)
                # Restrict imports to these fixtures, without changing global imports.
                builtins = dict(env['__builtins__'], __import__=lambda *a: fake)
                import types
                p._run = types.MethodType(types.FunctionType(
                    p._run.__code__, dict(env, __builtins__=builtins),
                    argdefs=p._run.__defaults__), p)
                p._retry_failed_review()
                self.assertEqual(env['_ReviewThread'].call_args.args[1], ['failed'])
                fake.request_lines.assert_not_called()
                worker.start.assert_called_once()
                if mode == 'cancel':
                    p._cancel_run()
                if mode == 'switch':
                    p._live_project.return_value = (Obj(project_id='same'), None)
                worker.ready.connect.call_args.args[0](Obj(receipt={}))
                self.assertEqual(p._show_result.call_count, int(mode == 'accept'))

    def test_refine_switch_cancel(self):
        funcs = methods('studio/studio_subtitle_tasks.py', {'_subtitle_task_current'})
        env = {}
        exec(compile(ast.Module(funcs, []), '<tasks>', 'exec'), env)
        project = Obj(project_id='same')
        page = Obj(project=project)
        task = Obj(project=project, ended=None, cancelled=False)
        current = env['_subtitle_task_current']
        self.assertTrue(current(page, task))
        page.project = Obj(project_id='same')
        self.assertFalse(current(page, task))
        page.project = project
        task.cancelled = True
        self.assertFalse(current(page, task))


if __name__ == '__main__':
    unittest.main(verbosity=2)
