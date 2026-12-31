"""Optional semantic evidence from a local, integrity-checked text vocabulary.

Use only the word embedding table, not an ASR transcription, generation or an
external embedding service. The local POS and event analysis remains usable
without a model. No transcript, vocabulary or vectors are written to disk.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path


def _embeddings(folder, words, checkpoint):
    import numpy as np
    from tokenizers import Tokenizer, models, pre_tokenizers
    from ..model_integrity import verify_model_files

    checkpoint("正在校验本机词向量来源",42)
    folder = verify_model_files("qwen_asr",folder)
    spec = json.loads((folder/"model.safetensors.index.json").read_text("utf8"))
    tensor = "thinker.model.embed_tokens.weight"
    name = spec["weight_map"][tensor]
    if Path(name).name != name or not name.endswith(".safetensors"):
        raise ValueError("不是本地向量表")
    path = folder/name
    with path.open("rb") as stream:
        n = int.from_bytes(stream.read(8),"little")
        if not 0 < n < 8*1024*1024:
            raise ValueError("向量目录长度不符")
        header = json.loads(stream.read(n))[tensor]
        count,width = header["shape"]
        start,stop = header["data_offsets"]
        if (header["dtype"] != "BF16" or width!=2048 or count!=151936 or
                not 0<=start<stop<=path.stat().st_size-8-n or stop-start != count*width*2):
            raise ValueError("向量表不符")
        tokenizer = Tokenizer(models.BPE.from_file(str(folder/"vocab.json"),str(folder/"merges.txt")))
        tokenizer.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
        table = np.memmap(stream,dtype="<u2",mode="r",offset=8+n+start,shape=(count,width))
        rows = {}
        for i,word in enumerate(words):
            if not i%128:
                checkpoint("正在核对同一事件的不同说法",42)
            ids = tokenizer.encode(word).ids
            if not ids or len(ids)>10 or not 0<=min(ids)<=max(ids)<count:
                continue
            # Convert just the requested bfloat16 rows. The mapping is read only.
            vector = (table[ids].astype(np.uint32)<<16).view("<f4").mean(axis=0)
            norm = np.linalg.norm(vector)
            if np.isfinite(norm) and norm>1.e-6:
                rows[word] = vector/norm
        del table
        return rows


@dataclass
class WordSpace:
    rows: dict
    status: str
    aliases: dict = field(default_factory=dict)

    @classmethod
    def load(cls, feats, df, checkpoint):
        from ..runtime_paths import resolve_model_dir
        from ..model_integrity import ModelIntegrityError
        if not feats:
            return cls({}, "没有可用字幕")
        # Prefer content-bearing words, not names repeated in every other line.
        terms = {t for f in feats for t in f.words
                 if 2<=len(t)<=16 and df[t] <= max(6,len(feats)*.03)}
        if not terms:
            return cls({}, "没有可比对的主题词")
        try:
            folder = resolve_model_dir("Qwen3-ASR-1.7B")
            if not (folder/"model.safetensors.index.json").is_file():
                return cls({}, "降级，未安装词向量来源，使用词性与事件关系")
            data = _embeddings(folder,sorted(terms,key=lambda t:(-df[t],t))[:3072],checkpoint)
        except (OSError,ImportError,ValueError,KeyError,IndexError,TypeError,AttributeError,ModelIntegrityError):
            return cls({}, "降级，本机词向量不可用，保留词性与事件关系")
        if not data:
            return cls({}, "降级，词向量未覆盖台词")
        return cls(data, "Qwen3-ASR 本机词向量（非生成式）", _alias_index(feats,data,checkpoint))

    def related(self, left, right):
        if not self.rows:
            return 0., ""
        # Count *different* words only. Exact lexical matches are already
        # scored by the posting index. Limit repeated work on long utterances.
        a = sorted(t for t in left-right if t in self.rows)[:8]
        b = sorted(t for t in right-left if t in self.rows)[:12]
        best = (.0, "")
        for x in a:
            for y in b:
                if x in y or y in x:
                    continue
                value = float(self.rows[x]@self.rows[y])
                if value>.21:
                    best = max(best,(min(1.,(value-.21)/.17),x+" / "+y))
        return best


def _alias_index(feats, rows, checkpoint):
    """Retrieve distant rephrasings, not just the last few open commitments.

    Only compare content words involved in commitments and returns. Use
    bounded blocks. Multiple plausible terms are compared using earlier
    speakers and timing. No vocabulary or dense matrix survives analysis.
    """
    import numpy as np
    topics = sorted({w for f in feats if f.promise for w in getattr(f,"words",f.actors) if w in rows})
    wanted = sorted({w for f in feats if f.turn or f.reply or f.explicit_return
                     for w in getattr(f,"words",f.actors) if w in rows})
    if not topics or not wanted:
        return {}
    # Cap the compute as well as memory on hours of unbroken speech.
    if len(topics)>512:
        topics = topics[::(len(topics)+511)//512]
    matrix = np.asarray([rows[w] for w in topics],dtype=np.float32)
    aliases = {}
    for offset in range(0,len(wanted),48):
        checkpoint("正在查找前后不同说法",42)
        keys = wanted[offset:offset+48]
        queries = np.asarray([rows[w] for w in keys],dtype=np.float32)
        scores = np.einsum("ik,jk->ij",queries,matrix)
        for key,values in zip(keys,scores):
            # An exact shared noun already has a source posting. Do not attach
            # it a second time via a weaker, semantically similar subject.
            best = int(values.argmax())
            second = float(np.partition(values,-2)[-2]) if len(values)>1 else 0.
            if topics[best]==key or values[best]<.28 or values[best]-second<.015:
                continue
            # A nearby alternative can be the original referent. Limit
            # neighbours and let the forward-only posting search arbitrate.
            candidates = np.flatnonzero(values>=max(.28,float(values[best])-.12))
            aliases[key] = tuple(topics[i] for i in sorted(candidates,key=lambda j:-values[j])[:3])
    return aliases
