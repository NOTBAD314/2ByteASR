"""Regression for pasted local model-list URLs. No network or settings."""
import unittest
from twobyteasr.providers.llm_config import endpoint_url, models_url, normalize_base_url


class LocalModelListURL(unittest.TestCase):
    def test_local_list_as_base(self):
        for base in ('http://127.0.0.1:11434/v1', 'http://localhost:8080/proxy/v1',
                     'https://[::1]:1234/v1'):
            with self.subTest(base=base):
                pasted = '  ' + base + '/models/  '
                self.assertEqual(endpoint_url(pasted, 'openai_compatible_chat', 'org/model:Q4'),
                                 base + '/chat/completions')
                self.assertEqual(models_url(pasted), base + '/models')
                self.assertEqual(normalize_base_url(pasted), base + '/models')

    def test_existing_routes(self):
        host = 'http://localhost:8080'
        self.assertEqual(models_url(host), host + '/v1/models')
        self.assertEqual(endpoint_url(host + '/v1/chat/completions/', 'auto'), host + '/v1/chat/completions')
        for base in ('https://relay.invalid/v1/models', host + '/models', host + '/v1/models/sub',
                     'https://localhost.invalid/v1/models'):
            self.assertEqual(endpoint_url(base, 'auto'), base + '/chat/completions')


if __name__ == '__main__':
    unittest.main()
