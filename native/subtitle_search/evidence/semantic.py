"""Would vectors of a small language model find captions by meaning? Asks 30 questions that share few words with their answers.

    pip install onnxruntime tokenizers numpy
    python evidence/semantic.py MODEL_FOLDER CORPUS/10000.jsonl > evidence/semantic.json

MODEL_FOLDER holds tokenizer.json, model.onnx and model_quantized.onnx of Xenova/bge-small-zh-v1.5 (MIT). The questions were
written before the first run. A made-up caption that also answers a question counts as wrong, so the real results are a bit better.
"""
import json
import sys
import time
from pathlib import Path
import subprocess

import numpy as np
import onnxruntime
from tokenizers import Tokenizer

HERE = Path(__file__).resolve().parent
folder, crowd_file = Path(sys.argv[1]), Path(sys.argv[2])
HINT = "为这个句子生成表示以用于检索相关文章："
tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json")).compile()  # tokenizers 1.0


class Model:
    def __init__(self, name):
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 4
        self.run = onnxruntime.InferenceSession(str(folder / name), options, providers=["CPUExecutionProvider"])
        self.names = {i.name for i in self.run.get_inputs()}

    def vectors(self, texts, batch=64):
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        out = np.empty((len(texts), 512), np.float32)
        for at in range(0, len(order), batch):
            part = order[at:at + batch]
            rows = [r.ids[:512] for r in tokenizer.encode_batch([texts[i] for i in part])]
            ids, mask = np.zeros((2, len(rows), max(map(len, rows))), np.int64)
            for n, row in enumerate(rows):
                ids[n, :len(row)], mask[n, :len(row)] = row, 1
            feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
            first = self.run.run(None, {k: v for k, v in feed.items() if k in self.names})[0][:, 0]
            out[part] = first / np.linalg.norm(first, axis=1, keepdims=True)
        return out


stream = [(c["id"], c["text"]) for c in json.loads((HERE.parent / "scenarios/stream.2byteproj").read_text("utf-8"))["cues"]]
crowd = [json.loads(line) for line in crowd_file.read_text("utf-8").splitlines()]
questions = [json.loads(line) for line in (HERE / "semantic_questions.jsonl").read_text("utf-8").splitlines()]
keys = [k for k, _ in stream] + [""] * len(crowd)
texts = [t for _, t in stream] + [c["text"] for c in crowd]


def score(ranked):
    """Share of questions with a right caption among the first 1, 5 and 10; `ranked` gives caption numbers, best first."""
    places = [next((n for n, i in enumerate(row) if keys[i] in q["cues"]), 10**9) for row, q in zip(ranked, questions)]
    return {f"in_first_{n}": round(sum(p < n for p in places) / len(places), 3) for n in (1, 5, 10)}, places


report = {"questions": len(questions), "stream_captions": len(stream), "made_up_captions": len(crowd), "models": {}}
for name in ("model.onnx", "model_quantized.onnx"):
    start = time.perf_counter()
    model = Model(name)
    loaded = time.perf_counter() - start
    start = time.perf_counter()
    all_ = model.vectors(texts)
    spent = time.perf_counter() - start
    small = np.clip(np.round(all_ * 127), -127, 127).astype(np.int8)
    model.vectors(["预热"])
    one = []
    for q in questions:
        start = time.perf_counter()
        model.vectors([q["ask"]])
        one.append((time.perf_counter() - start) * 1000)
    row = {"file_mb": round((folder / name).stat().st_size / 1e6, 1), "load_ms": round(loaded * 1000), "captions_per_second": round(len(texts) / spent),
           "question_to_vector_ms": {"p50": round(sorted(one)[len(one) // 2], 2), "max": round(max(one), 2)}}
    for way, prefix in (("plain", ""), ("with_hint", HINT)):
        asked = model.vectors([prefix + q["ask"] for q in questions])
        exact = asked @ all_.T
        rounded = np.round(asked * 127) @ small.T.astype(np.float32)
        only = exact[:, :len(stream)]
        found, places = score(np.argsort(-exact, axis=1)[:, :200])
        row[way] = {"in_the_stream_alone": score(np.argsort(-only, axis=1))[0], "with_the_crowd": found,
                    "with_the_crowd_int8_vectors": score(np.argsort(-rounded, axis=1)[:, :200])[0]}
        if way == "plain":
            row["examples"] = [{"ask": q["ask"], "place": p + 1 if p < 10**9 else None, "first": [texts[i] for i in np.argsort(-exact[n])[:3]]} for n, (q, p) in enumerate(zip(questions, places))]
    report["models"][name] = row

# The same questions to the engine as it is.
program = HERE.parent / "target/release/subsearch"
lines = [{"id": 0, "do": "update", "update": {"op": "reconcile", "project": {"project_id": "p", "epoch": "1", "revision": 1}, "rows": [
    {"cue_id": f"{i}", "text": t, "start_ms": i * 1000, "end_ms": i * 1000 + 900} for i, t in enumerate(texts)]}}]
for q in questions:
    lines.append({"id": 1, "do": "search", "query": {"find": {"kind": "text", "text": q["ask"], "match": "all"}, "order": "relevance", "limit": 200}})
    lines.append({"id": 2, "do": "search", "query": {"find": {"kind": "similar", "text": q["ask"], "min_score": 0.05}, "order": "relevance", "limit": 200}})
answers = [json.loads(line) for line in subprocess.run([program, "serve"], input="\n".join(json.dumps(x, ensure_ascii=False) for x in lines).encode(), capture_output=True, check=True).stdout.splitlines()]
ranked = {n: [[int(r["captions"][0]["key"]) for r in a["ok"]["results"]] for a in answers if a["id"] == n] for n in (1, 2)}
report["engine_all_levels"], report["engine_similar"] = score(ranked[1])[0], score(ranked[2])[0]

# Speed of looking through 100,000 vectors does not depend on what is in them.
dice = np.random.default_rng(1)
many = dice.integers(-127, 128, (100_000, 512), np.int8)
times = []
for _ in range(20):
    asked = dice.standard_normal(512, np.float32)
    start = time.perf_counter()
    scores = np.concatenate([many[at:at + 4096].astype(np.float32) @ asked for at in range(0, len(many), 4096)])
    np.argpartition(-scores, 50)[:50]
    times.append((time.perf_counter() - start) * 1000)
report["flat_search_100000_ms"] = {"p50": round(sorted(times)[10], 1), "max": round(max(times), 1)}
report["vectors_100000_mb"] = round(many.nbytes / 1e6, 1)
print(json.dumps(report, ensure_ascii=False, indent=1))
