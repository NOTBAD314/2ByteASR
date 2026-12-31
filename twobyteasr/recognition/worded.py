"""Chinese wording that remembers its template.

A result is worded once, in Chinese, without reading the user's language: the
same words go into the report, the history and the completion page. A page in
another language asks the text to say itself again.
"""
from __future__ import annotations


class Worded(str):
    def __new__(cls, template, values=None):
        text = str.__new__(cls, template.format(**values) if values else template)
        text.template, text.values = template, dict(values or {})
        return text

    def __reduce__(self):
        return (Worded, (self.template, self.values))

    def localized(self, language):
        from ..i18n import translate
        said = translate(self.template, language)
        return said.format(**{key: localized(value, language) for key, value in self.values.items()}) if self.values else said

    def display(self):
        """For ``bind_text``: the widget follows a later language switch."""
        from ..i18n import TranslatedText
        return TranslatedText(self.template, {key: value.display() if isinstance(value, Worded) else value
                                              for key, value in self.values.items()})


def joined(parts, separator):
    parts = list(parts)
    return Worded(separator.join(f'{{part{i}}}' for i in range(len(parts))),
                  {f'part{i}': part for i, part in enumerate(parts)})


def localized(text, language):
    return text.localized(language) if isinstance(text, Worded) else text


def display(text):
    return text.display() if isinstance(text, Worded) else text
