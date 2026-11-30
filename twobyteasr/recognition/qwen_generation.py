"""Generation evidence and bounded recovery for local Qwen audio windows."""
import math
import re


def initial_token_budget(seconds, language, configured, *, ceiling=1024):
    rate = {"Japanese": 12, "Chinese": 9, "Korean": 10, "English": 7}.get(language, 10)
    return min(max(ceiling, configured), max(configured, math.ceil(max(0, seconds) * rate) + 32))


def retry_token_budget(seconds, previous, *, ceiling=1024):
    # Only called after a measured limit hit. Japanese output can contain
    # several tokens per spoken word; keep the retry bounded and per-window.
    return min(ceiling, max(int(previous)*2, int(previous)+64, math.ceil(max(0,seconds)*12)+32))


def generation_measure(ids, *, eos_ids, limit, input_tokens):
    eos=set(eos_ids if isinstance(eos_ids,(tuple,list,set)) else [eos_ids])-{None}
    stop=next((i for i,token in enumerate(ids) if token in eos),None)
    count=stop+1 if stop is not None else len(ids)
    hit=stop is None and count>=limit
    generated = ids[:stop] if stop is not None else ids
    loop = any(len(generated) >= 8 * width and generated[-8 * width:] == generated[-width:] * 8
               for width in range(2, 17))
    return dict(output_tokens=count,input_tokens=int(input_tokens),max_new_tokens=int(limit),
        eos_observed=stop is not None,token_limit_reached=hit, repetition_loop=loop,
        stop_reason='repetition_loop' if loop else 'eos' if stop is not None else 'max_new_tokens' if hit else 'other_stop')


def generation_incomplete(receipt):
    return bool(receipt and (receipt.get("token_limit_reached")
                            or receipt.get("stop_reason") in {"other_stop", "repetition_loop"}))


def join_overlap(left, right, language):
    """Join complete overlapping decodes only with a unique exact seam."""
    left, right = left.strip(), right.strip()
    if language in {"Japanese", "Chinese", "Korean"}:
        matches = [size for size in range(3, min(24, len(left), len(right)) + 1)
                   if left.endswith(right[:size]) and sum(char.isalnum() for char in right[:size]) >= 3]
        if len(matches) != 1:
            return None
        return left + right[matches[0]:]
    left_words = list(re.finditer(r"\S+", left))
    right_words = list(re.finditer(r"\S+", right))
    matches = [count for count in range(2, min(8, len(left_words), len(right_words)) + 1)
               if [m.group() for m in left_words[-count:]] == [m.group() for m in right_words[:count]]]
    if len(matches) != 1:
        return None
    return left + right[right_words[matches[0] - 1].end():]
