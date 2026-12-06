"""Original-offset Aho-Corasick matching with the resolver's ASCII boundary semantics."""
from collections import deque
from functools import lru_cache
from typing import NamedTuple

RULE_VERSION = 1
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz")
_WORD = frozenset("0123456789_abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")


class Span(NamedTuple):
    left: int
    right: int

    def start(self):
        return self.left

    def end(self):
        return self.right

    def span(self):
        return self.left, self.right


class _Trie:
    def __init__(self, keys):
        self.edges = [{}]
        self.fail = [0]
        self.output = [0]
        self.terminal = [0]
        for key in keys:
            node = 0
            for char in key:
                child = self.edges[node].get(char)
                if child is None:
                    child = len(self.edges)
                    self.edges[node][char] = child
                    self.edges.append({})
                    self.fail.append(0)
                    self.output.append(0)
                    self.terminal.append(0)
                node = child
            self.terminal[node] = len(key)
        queue = deque(self.edges[0].values())
        while queue:
            parent = queue.popleft()
            for char, node in self.edges[parent].items():
                fallback = self.fail[parent]
                while fallback and char not in self.edges[fallback]:
                    fallback = self.fail[fallback]
                fallback = self.edges[fallback].get(char, 0)
                self.fail[node] = fallback
                self.output[node] = fallback if self.terminal[fallback] else self.output[fallback]
                queue.append(node)

    def iter(self, text):
        node = 0
        for end, char in enumerate(text):
            while node and char not in self.edges[node]:
                node = self.fail[node]
            node = self.edges[node].get(char, 0)
            matched = node if self.terminal[node] else self.output[node]
            while matched:
                yield end, self.terminal[matched]
                matched = self.output[matched]


class LiteralAutomaton:
    def __init__(self, keys, *, native=True):
        keys = tuple(k.translate(_ASCII_LOWER) for k in keys if k)
        try:
            if native:
                import ahocorasick
            else:
                ahocorasick = None
        except ImportError:
            ahocorasick = None
        if ahocorasick is None or not getattr(ahocorasick, "unicode", False):
            self.backend = "python"
            self.machine = _Trie(keys)
        else:
            self.backend = "pyahocorasick"
            self.machine = ahocorasick.Automaton(ahocorasick.STORE_INTS)
            for key in keys:
                self.machine.add_word(key, len(key))
            self.machine.make_automaton()

    def finditer(self, text):
        # The original regex uses re.I | re.ASCII. Unicode casefold() here
        # would expand ß and move offsets, and would newly accept e.g. Kelvin K.
        folded = text.translate(_ASCII_LOWER)
        best = [0] * len(text)
        for last, length in self.machine.iter(folded):
            end = last + 1
            start = end - length
            if start and text[start] in _WORD and text[start-1] in _WORD:
                continue
            if end < len(text) and text[last] in _WORD and text[end] in _WORD:
                continue
            if end > best[start]:
                best[start] = end
        cursor = 0
        for start, end in enumerate(best):
            if end and start >= cursor:
                yield Span(start,end)
                cursor = end


@lru_cache(maxsize=6)
def compiled(version, libraries, script, keys):
    """Snapshots with a reused external revision still need identical keys."""
    return LiteralAutomaton(keys) if keys else None
