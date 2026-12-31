"""Optional local vectors for captions. Nothing is downloaded: the caller names files that are already here.

Two kinds are supported, and anything else with ``name`` and ``embed`` works the same:

* ``WordVectors``: a table of word vectors (``.npz`` with ``words``, ``rows`` and ``vectors``, or word2vec
  text). A caption is the weighted mean of its words. Small and fast, knows nothing about word order.
* ``SentenceModel``: a sentence encoder as ONNX plus ``tokenizer.json`` (for example a BGE small model).
  Needs ``onnxruntime`` and ``tokenizers``, which the app does not require.

Short captions carry little meaning by themselves, so each is embedded with the captions next to it.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

from .contract import key_of
from .lexicon import fold, words


def _fingerprint(path: Path) -> str:
    size = path.stat().st_size
    with path.open('rb') as handle:
        head = handle.read(1 << 20)
    return hashlib.blake2s(head + str(size).encode(), digest_size=6).hexdigest()


class WordVectors:
    def __init__(self, path):
        import numpy
        path = Path(path)
        self.name = f'words-{path.stem}-{_fingerprint(path)}'
        if path.suffix == '.npz':
            with numpy.load(path, allow_pickle=False) as data:
                self.rows = {str(word): int(row) for word, row in zip(data['words'], data['rows'])}
                self.table = data['vectors'].astype('float32')
        else:
            self.rows, table = {}, []
            with path.open(encoding='utf-8') as handle:
                for line in handle:
                    parts = line.split()
                    if len(parts) > 2:
                        self.rows[parts[0]] = len(table)
                        table.append([float(value) for value in parts[1:]])
            self.table = numpy.asarray(table, dtype='float32')
        norms = numpy.linalg.norm(self.table, axis=1, keepdims=True)
        self.table = self.table / numpy.where(norms > 0, norms, 1)

    def embed(self, texts):
        result = []
        for text in texts:
            found = [self.table[self.rows[word]] for word in words(fold(text)) if word in self.rows]
            result.append([float(value) for value in sum(found) / len(found)] if found else [0.0] * self.table.shape[1])
        return result


class SentenceModel:
    def __init__(self, model, tokenizer, *, batch=32, longest=128):
        import onnxruntime
        from tokenizers import Tokenizer
        model = Path(model)
        self.name = f'sentence-{model.stem}-{_fingerprint(model)}'
        self.batch = batch
        self.session = onnxruntime.InferenceSession(str(model), providers=['CPUExecutionProvider'])
        self.inputs = {row.name for row in self.session.get_inputs()}
        self.tokenizer = Tokenizer.from_file(str(tokenizer))
        self.tokenizer.enable_truncation(longest)
        self.tokenizer.enable_padding()

    def embed(self, texts):
        import numpy
        result = []
        for at in range(0, len(texts), self.batch):
            rows = self.tokenizer.encode_batch(list(texts[at:at + self.batch]))
            feed = {'input_ids': [row.ids for row in rows], 'attention_mask': [row.attention_mask for row in rows],
                    'token_type_ids': [row.type_ids for row in rows]}
            first = self.session.run(None, {name: numpy.asarray(value, dtype='int64') for name, value in feed.items() if name in self.inputs})[0]
            vectors = first[:, 0] if first.ndim == 3 else first         # the [CLS] position is the sentence for BGE
            vectors = vectors / numpy.maximum(numpy.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)
            result.extend([float(value) for value in row] for row in vectors)
        return result


def caption_vectors(source, model, cache) -> list[list[float]]:
    """One vector per caption, embedded with its neighbours; only texts not seen before reach the model."""
    texts = []
    cues = source.cues
    for at, cue in enumerate(cues):
        near = [cues[row].text for row in (at - 1, at, at + 1)
                if 0 <= row < len(cues) and abs(cues[row].start_ms - cue.start_ms) < 20_000]
        texts.append(' '.join(near))
    keys = [key_of(model.name, text, size=12) for text in texts]
    found = {key: cache.get('vector', key) for key in keys}
    missing = [key for key in dict.fromkeys(keys) if found[key] is None]
    text_of = dict(zip(keys, texts))
    for key, vector in zip(missing, model.embed([text_of[key] for key in missing]) if missing else ()):
        found[key] = [round(value, 5) for value in vector]
        cache.put('vector', key, found[key])
    cache.made['vector'] += len(missing)
    cache.reused['vector'] += len(cues) - len(missing)
    centre = [sum(column) / len(keys) for column in zip(*(found[key] for key in keys))]
    rows = []                       # what every caption of the video has in common says nothing about its topics
    for key in keys:
        row = [value - mean for value, mean in zip(found[key], centre)]
        norm = math.sqrt(sum(value * value for value in row))
        rows.append([value / norm for value in row] if norm else row)
    return rows
