import unittest
from twobyteasr.app.pairing_guide import preview, commit, undo
from twobyteasr.storage.settings import DEFAULT_SETTINGS

class Workflows(unittest.TestCase):
    def test_roundtrip(self):
        for key in ('fast','quality','local','stream'):
            plan = preview(DEFAULT_SETTINGS, key)
            saved = commit(DEFAULT_SETTINGS, plan)
            self.assertEqual(undo(saved, plan), DEFAULT_SETTINGS)
            self.assertNotEqual(saved, DEFAULT_SETTINGS)


    def test_cloud_to_local_and_external_changes(self):
        from copy import deepcopy
        from twobyteasr.recognition.recognition_choices import run_disclosure
        before = deepcopy(DEFAULT_SETTINGS)
        before["models"].update(primary_asr_backend="api", qwen_asr_backend="api")
        before["switches"].update(grouping_ai_editor=True, enable_ai_polish=True, use_ai_grouping=True)
        plan = preview(before, "local")
        saved = commit(before, plan)
        self.assertEqual(run_disclosure(saved)["uploads"], [])
        self.assertFalse(run_disclosure(saved)["paid"])
        self.assertFalse(saved["switches"]["grouping_ai_editor"])
        self.assertEqual(undo(saved, plan), before)
        saved["switches"]["background_lyrics"] = False
        self.assertFalse(undo(saved, plan)["switches"]["background_lyrics"])
        saved["models"]["primary_asr_backend"] = "moss"
        with self.assertRaises(ValueError):
            undo(saved, plan)
        with self.assertRaises(ValueError):
            commit(saved, plan)

    def test_disagreement_requires_same_sample(self):
        from twobyteasr.app.pairing_probe import sample, SAMPLE, main
        from twobyteasr.app.pairing_guide import comparison
        from pathlib import Path
        self.assertGreater(len(sample()), 16000)
        with self.assertRaises(ValueError):
            main(Path.cwd(), ["api"])
        row = dict(model="paraformer", load=1.5, seconds=0.2, sample=SAMPLE, terms=[], text="吐白")
        other = dict(row, model="sensevoice", text="兔白。")
        self.assertIn("吐 / 兔", comparison([row, other]))
        self.assertNotIn("吐 / 兔", comparison([row, dict(other, sample="other")]))
        self.assertNotIn("准确率", comparison([row, other]))
        self.assertIn("缺少", comparison([dict(model="sensevoice", error="FileNotFoundError")]))
