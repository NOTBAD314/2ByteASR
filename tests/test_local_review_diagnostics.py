"""Local interactive review is a preview, including failures before an edit."""
import unittest

import subtitle_core  # noqa: F401 - initialise the production correction facade first

from twobyteasr.subtitle_rules.polishing import _polish_fallback_message


class TestLocalReviewMessages(unittest.TestCase):
    def test_http_rejection_does_not_claim_cloud_or_asr_restore(self):
        error = RuntimeError("HTTP 400 response_format unsupported")
        text = _polish_fallback_message("request_rejected", error, local_review=True)
        self.assertIn("本地校对", text)
        self.assertIn("保留当前字幕", text)
        self.assertIn("HTTP 400", text)
        self.assertNotIn("云端", text)
        self.assertNotIn("ASR", text)
        self.assertIn("云端校对", _polish_fallback_message("request_rejected", error))

    def test_specific_actionable_messages_are_not_replaced(self):
        for category in ("structured_output_truncated", "response_json_error",
                         "structured_empty_response", "structured_json_parse_error"):
            with self.subTest(category=category):
                local = _polish_fallback_message(category, ValueError(), local_review=True)
                self.assertEqual(local, _polish_fallback_message(category, ValueError()))
                self.assertNotIn("云端", local)


if __name__ == '__main__':
    unittest.main(verbosity=2)
