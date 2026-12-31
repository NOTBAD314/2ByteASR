"""「字幕自动避让」says what the project says, also after an undo and when the change is refused."""
from tests.test_reload_while_the_writer_starts import studio


def test_the_switch_follows_the_project(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        box = page.auto_stacking_toggle
        has = lambda: bool(page.project.studio_state.get('auto_subtitle_stacking', True))
        assert box.isChecked() and has()
        box.click()
        assert not box.isChecked() and not has()
        if page.undo_stack.canUndo():               # without the writer it is no step of the history
            page.undo_stack.undo()
            assert box.isChecked() and has()
            page.undo_stack.redo()
            assert not box.isChecked() and not has()

        def refuse(*_):
            raise RuntimeError('the writer refused')
        monkeypatch.setattr(page.undo_stack, 'push', refuse)
        monkeypatch.setattr('twobyteasr.studio.project_defaults.ProjectDefaultsCommand.redo', refuse)
        changes = []
        monkeypatch.setattr(page, '_changed', lambda *_: changes.append(1))
        box.click()
        assert not box.isChecked() and not has() and not changes
