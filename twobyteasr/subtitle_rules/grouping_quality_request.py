"""Budgeted request-only source slices and bounded local quality retries."""
from __future__ import annotations

import copy
from dataclasses import replace
import json
import threading
import time
from collections import Counter

from .grouping_quality import SourceIndex, correction_seam, long_relative_clause


def context_text(context, side):
    value = (context or {}).get(side, "")
    if isinstance(value,list):
        value = "".join(str(row.get("text", "")) for row in value)
    return str(value)[-96:] if side=="before" else str(value)[:96]


class QualityRetryBudget:
    """Correction allowance shared by all batches/children in one grouping run.

    2026-11-18: the allowance used to be taken in batch order (a later batch
    waited for every earlier one), so the first batches spent all 16 requests
    and the second half of a long video went straight to local fallback. Each
    batch now has its own fair share of the task allowance, computed from the
    registered batch count, and every request carries all of that batch's
    failed windows. Grants depend only on the batch's own use, so the result
    does not depend on thread completion order. Totals stay capped.
    """

    MIN_SHARE = 1
    MAX_SHARE = 1       # one combined hard-error repair per original remote batch
    MAX_REQUESTS = 96
    RESERVE_CAP = 1024  # output tokens reserved for one multi-window request

    def __init__(self, *, requests=16, tokens=4096, seconds=120., clock=time.monotonic):
        self.base_requests = int(requests)
        self.base_tokens = int(tokens)
        self.seconds = seconds
        self.clock = clock
        self.started = None
        self.lock = threading.Lock()
        self.order = threading.Condition(self.lock)
        self.pending_batches = set()
        self.registered = set()
        self.used = Counter()
        self.child_rounds = Counter()
        self.requests_used = 0
        self.tokens_reserved = 0
        self.tokens_used = 0
        self.outcomes = Counter()

    # Limits are derived from the registered batches; a direct caller that
    # never registers is one batch.
    def _batches(self):
        return max(1, len(self.registered))

    @property
    def requests(self):
        base = self.base_requests
        if base <= 0:
            return 0
        if base < self.MIN_SHARE:
            return base
        return min(self.MAX_REQUESTS, max(base, self.MIN_SHARE*self._batches()))

    @property
    def tokens(self):
        return max(self.base_tokens, 256*self.requests) if self.base_tokens > 0 else 0

    def share(self):
        total = self.requests
        if total <= 0:
            return 0
        return max(1, min(self.MAX_SHARE, total//self._batches()))

    def record_outcome(self,outcome):
        with self.lock:
            self.outcomes[outcome]+=1

    def summary(self):
        with self.lock:
            result = dict(self.outcomes)
            result.update(requests_used=self.requests_used, requests_allowed=self.requests,
                          batch_share=self.share(), output_tokens_reserved=self.tokens_reserved,
                          output_tokens_used=self.tokens_used)
            return result

    def register_batches(self, indices):
        with self.order:
            indices = set(indices)
            self.pending_batches.update(indices)
            self.registered.update(indices)

    def finish_batch(self, index):
        with self.order:
            self.pending_batches.discard(index)
            self.order.notify_all()

    def take(self, max_tokens, batch_index=None, *, windows=1, beyond_share=False, child_round=None):
        """Reserve one request for ``batch_index``; None when nothing is left.

        Returns (output_token_reserve, timeout_seconds). The reason for a
        refusal is in ``refusal_reason(batch_index)``. ``beyond_share`` is the
        over-limit repair round. It may use unclaimed slots, but a
        refusal there would leave the line for a person.
        """
        first = str(batch_index).split('.')[0]
        key = first if batch_index is not None else '_'
        with self.lock:
            now = self.clock()
            if self.started is None:
                self.started = now
            remaining = self.seconds-(now-self.started)
            wanted = max(256, 64+48*max(1, int(windows)))
            # Keep one first attempt for each outstanding parent. A busy
            # worker must not spend later batches' share on its second round.
            # MAI has separate per-child quotas. Never raise the global caps.
            slots = self.requests - self.requests_used
            untouched = self._unserved_others(key) if child_round is None else 0
            if self.used[key] and slots <= untouched:
                return None
            available = self.tokens - self.tokens_reserved - 256 * min(untouched, max(0, slots - 1))
            reserve = min(self.RESERVE_CAP, wanted, int(max_tokens), available)
            exhausted_share = (self.child_rounds[(str(batch_index), child_round)] >= MAI_REQUESTS_PER_CHILD_ROUND
                               if child_round is not None else not beyond_share and self._share_exhausted(key))
            if self.requests_used >= self.requests or exhausted_share or reserve <= 0 or remaining <= .1:
                return None
            if child_round is not None:
                self.child_rounds[(str(batch_index), child_round)] += 1
            self.used[key] += 1
            self.requests_used += 1
            self.tokens_reserved += reserve
            return reserve, min(6.+1.5*max(1, int(windows)), 24., remaining)

    def _unserved_others(self, key):
        return sum(1 for index in self.pending_batches
                   if str(index) != key and not self.used[str(index)])

    def _share_exhausted(self, key):
        if self.used[key] < self.share():
            return False
        # Registered batches get one combined correction. Only unresolved
        # length violations may use the extra repair round.
        return bool(self.registered)

    def settle(self, reserve, used):
        """Return the unused part of a reservation (reserve vs actual use)."""
        with self.lock:
            used = max(0, min(int(reserve), int(used or 0)))
            self.tokens_used += used
            self.tokens_reserved -= int(reserve)-used

    def refusal_reason(self, batch_index=None, *, child_round=None):
        first = str(batch_index).split('.')[0]
        key = first if batch_index is not None else '_'
        with self.lock:
            if self.requests <= 0:
                return 'retry_disabled'
            if self.requests_used >= self.requests:
                return 'task_request_limit'
            if child_round is not None:
                if self.child_rounds[(str(batch_index), child_round)] >= MAI_REQUESTS_PER_CHILD_ROUND:
                    return 'child_round_limit'
            elif self.used[key] and self.requests - self.requests_used <= self._unserved_others(key):
                return 'reserved_for_first_attempts'
            elif self._share_exhausted(key):
                return 'batch_share_used'
            if self.started is not None and self.seconds-(self.clock()-self.started) <= .1:
                return 'task_time_limit'
            return 'task_token_limit'


def pause_space(text, raw_edge):
    """True when a space separates two Chinese characters at ``raw_edge`` (a marked pause)."""
    import re
    if not 1 < raw_edge < len(text) or text[raw_edge-1] != ' ':
        return False
    before = text[:raw_edge].rstrip(' ')
    return bool(before) and bool(re.match(r'[㐀-鿿]', before[-1])) and bool(re.match(r'[㐀-鿿]', text[raw_edge]))

# Statuses recorded for each owned window (grouping_quality_retry.status and
# the fallback receipt's reason); a window that never got a request is not
# reported as an exhausted retry.
RETRY_STATUSES = ('not_allocated', 'input_budget_conflict', 'request_failed', 'no_answer',
                  'rejected_by_gate', 'unchanged_with_violations', 'unchanged', 'improved')
# 2026-11-22: 16 (was 12) so one request per round still carries a batch's
# windows after dangling-edge checks added more of them.
MAX_WINDOWS_PER_REQUEST = 16
MAI_WINDOWS_PER_REQUEST = 6
MAI_REQUESTS_PER_CHILD_ROUND = 3


def owned_windows(quality, boundaries, *, advisory=True):
    """Failed neighbourhoods with immutable outer edges, as retry owns them."""
    from .ai_boundary_policy import windows
    result = []
    for left, right in windows(quality, boundaries, advisory=advisory):
        # A single pathological source/model span can itself be huge. Only
        # neighbouring legal word edges within 192 countable units are owned.
        if right-left > 192:
            choices = [x for x in quality.allowed if left < x <= left+192]
            right = choices[-1] if choices else min(right, left+192)
        if left not in {0, *boundaries} or right not in boundaries:
            # Keep the already accepted outer boundaries immutable.
            left = max((x for x in [0, *boundaries] if x <= left), default=0)
            right = min((x for x in boundaries if x >= right), default=quality.total)
        if right-left > 224 or right <= left:
            continue
        if result and left < result[-1][1]:
            result[-1] = (result[-1][0], max(right, result[-1][1]))
        else:
            result.append((left, right))
    return result


def candidate_answer(quality, result, left, right, marks):
    """One rule-scored segmentation of [left, right), offered to the AI as a reference.

    2026-11-22 (real DeepSeek run): after four rounds the model still answered
    现在终于轮到无敌的｜飞飞狐 or 幽默我的｜好学生 and never found 现在终于轮到｜
    无敌的飞飞狐登场啦. Each offered mark gets a penalty from the issues a cut
    there raises (hard 10, advisory 2) on top of a seam cost (punctuation 0,
    before a conjunction/pronoun/time word/preposition .3, inside a word or
    before a complement 3, otherwise 1); the cheapest path with every line
    within the limit wins, each line costs 1 so fewer lines are preferred.
    The AI may adopt it or answer better; its answer is gated as always.
    Returns window-relative boundaries, or None.

    2026-11-22 (user, 1 h stream): the reference joined complete clauses into
    13–14 character lines because every line cost the same and any cut could
    move. Current cuts with no issue of their own now stay fixed; a measured
    clause pause (≥ 0.3 s) is a free seam; a line longer than three quarters
    of the limit costs extra, so an over-long clause is split near its middle
    rather than filled to the limit.
    """
    from .ai_boundary_policy import (inspect, HARD_KINDS, DANGLING_PREPOSITIONS, flagged_edges,
                                     CLAUSE_PAUSE_SECONDS)
    from .grouping_syntax import DIRECTIONAL_COMPLEMENTS, RESULTATIVE_COMPLEMENTS
    RESULT_COMPLEMENTS = DIRECTIONAL_COMPLEMENTS | RESULTATIVE_COMPLEMENTS
    inner = [m for m in marks if left < m < right]
    if not inner or right - left > 192:
        return None
    flagged = flagged_edges(quality, result)
    fixed = {x for x in result if left < x < right and x not in flagged}
    from .ai_boundary_policy import boundary_structure_violations, is_flash_fragment
    damaged = {edge for edge, reason in boundary_structure_violations(quality, set(inner) - set(result))
               if reason != "modifier_without_head" or not long_relative_clause(quality, left, edge, right)}
    seams = {m: correction_seam(quality, left, m, right) for m in inner}
    inner = sorted({m for m in inner if not seams[m][0] and m not in damaged} | fixed)
    outside = [x for x in result if not left < x <= right]
    starts = {t['start']: t for t in getattr(quality, 'tagged_tokens', ()) or ()}
    clause = set(getattr(quality, 'clause_edges', ())) | set(getattr(quality, 'source_edges', ()))
    penalty = {}
    for mark in inner:
        issues = [x for x in inspect(quality, sorted(set(outside) | {mark, right}), advisory=True)
                  if x['start'] == x['end'] == mark]
        left_raw = quality.index.text[:quality.index.raw_edges[mark]].rstrip()
        token = starts.get(mark, {})
        # A natural seam is cheap: after punctuation, before a conjunction,
        # a subject pronoun or a time word, or at a clause/source edge.
        if (left_raw.endswith(('。', '！', '？', '，', '、', '；', '…', '.', '!', '?', ',', ';'))
                or quality.pauses.get(mark, 0.) >= CLAUSE_PAUSE_SECONDS
                or mark in getattr(quality, 'pause_edges', ())):
            base = 0.
        elif (str(token.get('pos', '')).startswith(('c', 'r', 't')) or mark in clause
              or token.get('text') in DANGLING_PREPOSITIONS):
            base = .3
        elif not token or token.get('text') in RESULT_COMPLEMENTS:
            base = 3.   # inside a tokenizer word, or verb｜complement (轮｜到)
        else:
            base = 1.
        # A complete clause or legal marked pause beats a balanced midpoint.
        # Reporting verbs before a subordinate subject are often tagged as
        # verb/object splits, even though the object is the whole clause.
        if mark not in fixed and seams[mark][1]:
            base = -.8
            issues = [x for x in issues if x.get("reason") not in
                      {"copula_at_line_end", "verb_object_split"}]
        penalty[mark] = base + sum(10 if x['kind'] in HARD_KINDS else 2 for x in issues)
    for cut in fixed:
        penalty[cut] = 0.
    points = [left, *inner, right]
    best = {left: (0., [])}
    roomy = quality.max_chars-2
    for point in points[1:]:
        options = []
        for previous in points:
            if previous >= point or previous not in best or (
                    quality.length_cost(previous, point) > quality.max_chars and not quality.intact_overhang(previous, point)):
                continue
            if is_flash_fragment(quality, previous, point):
                continue
            if any(previous < cut < point for cut in fixed):
                continue  # a fixed cut is never joined over
            cost, path = best[previous]
            cost += 1. + (penalty.get(previous, 0) if previous != left else 0)
            if point - previous <= 2:
                cost += 3
            elif point - previous < 5:
                cost += .5
            if point - previous > roomy:
                cost += .15*(point - previous - roomy)
            options.append((cost, path + [point]))
        if options:
            best[point] = min(options, key=lambda option: (option[0], len(option[1])))
    if right not in best:
        return None
    return [x - left for x in best[right][1]]


def _window_body(quality, result, original, left, right, number, marks=None):
    from .ai_boundary_policy import inspect
    from .segmentation import marked_break_text
    current_issues = inspect(quality, result, advisory=True)
    window_marks = [x-left for x in (marks if marks is not None else quality.allowed) if left < x <= right]
    originals = [[a-left, b-left] for a, b in sorted(quality.source_ranges)
                 if left <= a < b <= right and b-a <= max(quality.max_chars, quality.intact_max)]
    lines = [[a-left, b-left] for a, b in zip([0, *result], result) if left <= a < b <= right]
    return dict(id=number, original_short_ranges=originals,
        intact_overhang=[[a,b] for a,b in originals+[x for x in lines if x not in originals]
                         if quality.intact_overhang(left+a,left+b)],
        source_text=quality.index.slice(left,right), total_length=right-left,
        marked_text=marked_break_text(quality.index.slice(left,right), [x for x in window_marks if x < right-left]),
        body_range=[left,right],
        read_only_context=dict(before=quality.index.slice(max(0,left-32),left),
                               after=quality.index.slice(right,min(quality.total,right+32))),
        allowed_boundaries=sorted(set(window_marks) | {right-left}),
        pause_spaces=sorted(x-left for x in quality.pause_edges if left < x < right and x-left in window_marks),
        required_boundaries=sorted(x-left for x in quality.required if left < x < right),
        preferred_boundaries=sorted(x-left for x in quality.semantic_required if left < x < right),
        illegal_positions=[x-left for x in result if left < x < right and x in quality.forbidden],
        failed_constraints=[dict({k:v for k,v in x.items() if k != "phrase_window"},
                                 start=x["start"]-left, end=min(right,x["end"])-left)
                            for x in current_issues if left <= x["start"] < right],
        current_boundaries=[x-left for x in result if left < x <= right],
        current_answer=[quality.index.slice(a,b) for a,b in zip([left,*[x for x in result if left < x < right]],
                                                                [*[x for x in result if left < x < right],right])],
        original_ai_boundaries=[x-left for x in original if left < x <= right])


def _parse_windows(response, bodies):
    """{"windows":[{"id":n,"boundaries":[...]}]} → {id: cuts}; bad rows drop."""
    from .grouping_contract import parse_grouping_response
    from ..providers.response_json import subtitle_content, unique_object, AmbiguousResponse
    damaged = set()

    def window_object(pairs):
        try:
            return unique_object(pairs)
        except AmbiguousResponse:
            ids = [v for k, v in pairs if k == "id" and type(v) is int]
            if not ids:
                raise
            damaged.update(ids)
            return None

    raw = subtitle_content(response)
    data = json.loads(raw, object_pairs_hook=window_object)
    rows = data.get("windows") if isinstance(data, dict) else None
    # A legacy unaddressed answer is safe only for a single request. Never
    # overwrite an explicit ID, even when it is invalid or windows is null.
    if isinstance(data, dict) and len(bodies) == 1 and set(data) in (
            {"boundaries"}, {"boundaries", "id"}):
        rows = [{"id": bodies[0]["id"], **data}]
    answers, errors = {}, {}
    by_id = {body["id"]: body for body in bodies}
    seen = set()
    for row in rows if isinstance(rows, list) else ():
        key = row.get("id") if isinstance(row, dict) else None
        if type(key) is not int or key not in by_id:
            continue
        if key in seen:
            damaged.add(key)
        seen.add(key)
        if key in damaged:
            continue
        body = by_id[key]
        try:
            cuts, _ = parse_grouping_response(json.dumps(dict(boundaries=row.get("boundaries"))),
                                              body["source_text"])
            answers[row["id"]] = list(cuts)
        except Exception as exc:
            errors[row["id"]] = str(exc)[:200]
    for key in damaged.intersection(by_id):
        answers.pop(key, None)
        errors[key] = "同一窗口的编号或断点有冲突"
    return answers, errors


WINDOW_SCHEMA = {
    'type': 'object',
    'properties': {'windows': {'type': 'array', 'items': {'type': 'object', 'properties': {
        'id': {'type': 'integer'}, 'boundaries': {'type': 'array', 'items': {'type': 'integer'}}},
        'required': ['id', 'boundaries']}}},
    'required': ['windows'],
}


from .ai_boundary_policy import DEPENDENT_OPENERS  # noqa: E402 - shared with the advisory check


# A cut behind 的, 一个 or 就是 is weak, but it leaves two readable lines.
WEAK_PHRASE_REASONS = frozenset({'modifier_without_head', 'compound_nominal_split', 'verb_object_split',
                                 'copula_at_line_end'})


def readable_split(quality, cuts, left, right):
    """The model's own split of one line over the limit, weak at worst.

    选择粉色的 | 选择黄色的 | 选择绿色的 was refused three times for ending in 的 and
    the 15-character line stayed. Cuts inside a word or a term, in front of
    的/了, or behind a real connective stay refused.
    """
    from .ai_boundary_policy import boundary_structure_violations
    inside = (quality.hard_lexical_interiors | quality.explicit_word_interiors
              | set(getattr(quality, 'known_word_interiors', ())))
    inner = [x for x in cuts if left < x < right]
    if not inner or inside & set(inner):
        return False
    for edge in inner:
        line = quality.index.content[left:edge]
        reason = correction_seam(quality, left, edge, right)[0]
        copula = line.endswith('是') and not line.endswith(
            ('但是', '可是', '还是', '或是', '于是', '只是', '而是', '不是'))
        if line.endswith(('可是', '不过', '然后', '并且', '或者', '还是', '于是', '而是')):
            return False
        if reason and reason not in WEAK_PHRASE_REASONS and not (reason == 'stranded_connective' and copula):
            return False
    return all(reason in WEAK_PHRASE_REASONS
               for _, reason in boundary_structure_violations(quality, set(inner)))


def correction_regression(quality, before, candidate, left, right):
    """Why a changed window answer is worse than the answer it replaces, or ''.

    2026-11-19 (reported job, 18 corrections all logged "improved"): the gate
    only compared issue counts, so answers that fixed one flagged edge while
    opening a line with a particle (可以翻｜了一千二, 弱兵｜的花衣蝶,
    那不对｜了没事) or turning two lines into five (但是圣剑｜一个涅河｜拖拉机…)
    replaced acceptable model lines. A correction may not open a line with
    such a particle, and may not split the window into more than one extra
    line beyond what its length requires.
    """
    old = {x for x in before if left < x < right}
    new = {x for x in candidate if left < x < right}
    added = new-set(getattr(quality, 'required', ()))-old
    if added.intersection(getattr(quality, "hard_lexical_interiors", ())):
        return 'new_immutable_word_split'
    if getattr(quality, 'strict_model_boundaries', False):
        from .ai_boundary_policy import blocked_evidence_edges
        if added - set(quality.allowed) or added & blocked_evidence_edges(quality):
            return 'new_disallowed_boundary'
    content = quality.index.content
    from .ai_boundary_policy import boundary_structure_violations, flash_fragments, spoken_object_edge
    if flash_fragments(quality, candidate, left, right) - flash_fragments(quality, before, left, right):
        return 'new_short_display_fragment'
    if any(reason != "modifier_without_head" or not long_relative_clause(quality, left, edge, right)
           for edge, reason in boundary_structure_violations(quality, added)):
        return 'new_structural_damage'
    for edge in sorted(added):
        damage, _ = correction_seam(quality, left, edge, right)
        if damage:
            return damage
    # Only a line opening with a particle that completes the previous words.
    # Local word/POS sets are not used here: they also flag real fixes
    # (都一直在更新｜记得在主页…, 快速移动｜到上一条…). 的确, 地刺 and 过来
    # open words of their own and stay allowed.
    if any(x < len(content) and content[x] in DEPENDENT_OPENERS and x in quality.awkward
           and x+1 not in getattr(quality, 'known_word_interiors', ())
           for x in added):
        return 'new_syntactic_damage'
    # 2026-11-20 (reported job): the spare line let a 15-character line become
    # 然后知更鸟｜也是从第一期｜开始就有 and 以卡夫卡｜和她的音擎朱退仪｜各一把.
    # A window within its limits may still separate two expressions (看一下｜
    # 风墙), and a tight one may need a spare line to cut at a clause (26
    # characters: 长枪大剑和盾牌各有分工｜而让铁的关键就是敌人｜身上的残痕). A line
    # barely over the limit uses only the lines the limit needs.
    # 2026-11-22 (user, 1 h stream): 47 corrections joined lines that were
    # already within the limit into 13–14 character lines across clause
    # edges (你们别着急｜我跟你说… → 你们别着急我跟你说｜你们别着急这时候罗隐开完古镜｜之后…),
    # each logged "improved". A cut with no issue of its own stays unless the
    # line it joins is short, and a measured clause pause always stays.
    from .ai_boundary_policy import (natural_lines, flagged_edges, length_cost, short_join_limit,
                                     CLAUSE_PAUSE_SECONDS)
    removed = old-new-set(getattr(quality, 'required', ()))
    if getattr(quality, "commercial_rules", False):
        from .ai_boundary_policy import inspect
        kinds = {"semantic_boundary", "incomplete_expression", "word_or_dependency_split",
                 "dependent_opener", "dangling_edge"}
        def semantic_damage(cuts):
            return {(item["kind"], item.get("reason"), item["start"], item["end"])
                    for item in inspect(quality, cuts, advisory=True)
                    if item["kind"] in kinds and left <= item["start"] < right
                    and not (item.get("reason") in {"copula_at_line_end", "verb_object_split"}
                             and correction_seam(quality, left, item["start"], right)[1])}
        if semantic_damage(candidate)-semantic_damage(before):
            return "new_window_semantic_damage"
        if any(quality.pauses.get(cut, 0.) >= .5 and cut not in flagged_edges(quality, before)
               for cut in removed):
            return "removed_measured_clause_pause"
    if any(cut in quality.source_edges and spoken_object_edge(quality, cut) for cut in removed):
        return 'removed_spoken_quantity_boundary'
    if removed:
        flagged = flagged_edges(quality, sorted(before))
        edges = [0, *sorted(candidate)]
        for cut in removed - flagged:
            line_start = max(x for x in edges if x < cut)
            line_end = min(x for x in edges if x > cut)
            if (quality.pauses.get(cut, 0.) >= CLAUSE_PAUSE_SECONDS
                    or length_cost(quality, line_start, line_end) > short_join_limit(quality)):
                return 'merged_complete_lines'
    needed = natural_lines(quality, left, right)
    tight = length_cost(quality, left, right)/needed > .75*max(1, int(quality.max_chars))
    spare = 1 if len(old)+1 >= needed or tight else 0
    if len(new)+1 > max(len(old)+1, needed)+spare:
        return 'over_fragmented'
    return ''


def oversized(quality, boundaries, left, right):
    """A line within left..right takes more than twice the length limit."""
    edges = [x for x in sorted({0, *boundaries}) if left <= x <= right]
    return any(quality.length_cost(a, b) > 2*max(1, int(quality.max_chars)) for a, b in zip(edges, edges[1:]))


def retry_quality_windows(quality, original, local, *, provider, snapshot, schema,
                          budget, record, batch_index=None, source_spans=(), cancel_check=lambda: False,
                          refused=lambda: False, receipts=None, statuses=None):
    """Correct every failed neighbourhood of one batch in as few requests as possible.

    All failed windows of the batch go into one request (split only when the
    request exceeds MAX_WINDOWS_PER_REQUEST or the input budget). A second
    round, within the batch's fair share, sends the windows still failing
    back with the updated constraints. Text outside each window is read-only.
    ``statuses`` (optional dict) receives {(left, right): status}. ``cancel_check`` is the user;
    ``refused`` turns true once the service refused another batch: nothing more is asked then and
    the answer this batch already has stands.
    """
    from ..providers.provider_input_budget import prepare_input, InputBudgetError
    from ..providers.asr_provider_snapshot import classify_request_error
    from ..recognition.service import CancelledError
    from .ai_boundary_policy import (inspect, indivisible_spans, snap_offset_errors, break_candidates,
                                     place_on_marks, answer_score, blocked_evidence_edges, HARD_KINDS,
                                     blocking_issues, unsplittable_lengths)

    def window_blocking(boundaries, left, right):
        """Issues in the window that would leave the range unfinished."""
        issues = inspect(quality, boundaries)
        fixed = unsplittable_lengths(quality, issues)
        return [x for x in blocking_issues(issues) if left <= x['start'] < right and x not in fixed]
    result = list(local)
    statuses = {} if statuses is None else statuses
    request_number = 0
    exhausted = False
    rejected = {}
    mai_pause_aware = getattr(quality, "mai_pause_aware", False)
    max_windows = (min(MAI_WINDOWS_PER_REQUEST, max(1, (snapshot.max_output_tokens-64)//48))
                   if mai_pause_aware else MAX_WINDOWS_PER_REQUEST)
    from .grouping_request import uses_flash_grouping
    initial_issues = inspect(quality, result, advisory=False)
    if not any(issue['kind'] in HARD_KINDS
               for issue in initial_issues):
        return result
    marks = break_candidates(quality)
    guarded_edges = set(quality.hard_lexical_interiors)
    if getattr(quality, 'strict_model_boundaries', False):
        guarded_edges.update(blocked_evidence_edges(quality))
    best = {}   # window -> (score, window cuts) of the best AI answer seen
    usable = {}  # window -> (score, window cuts, gate reason, weak cut): refused answers that end an over-limit line
    # A first-pass split can have the same defect as a retry answer.
    damaged_splits = {tuple(x["phrase_window"]): ([x["start"], x["phrase_window"][1]], x["reason"])
                      for x in initial_issues if "phrase_window" in x}
    shown = set()     # issues already sent to the AI as failed_constraints
    stubborn = set()  # windows where the AI repeated a rejected answer
    for round_number in range(1, MAX_QUALITY_ROUNDS+OVERLIMIT_REPAIR_ROUNDS+1):
        overlimit_round = round_number > MAX_QUALITY_ROUNDS
        if exhausted and overlimit_round and round_number > MAX_QUALITY_ROUNDS+1:
            break  # the task totals refused the over-limit round itself
        # A window refused for its batch share may still get the over-limit round.
        skipped = {'input_budget_conflict'} if overlimit_round else {'not_allocated', 'input_budget_conflict'}
        targets = [w for w in owned_windows(quality, result, advisory=False) if statuses.get(w) not in skipped]
        hard = [issue for issue in inspect(quality, result, advisory=False)
                if issue['kind'] in HARD_KINDS]
        if overlimit_round:
            # 2026-12-07: only a line still over the limit is asked again, with
            # the answers already refused and why; nothing else is re-opened.
            hard = [issue for issue in hard if issue['kind'] == 'length'
                    and any(x == issue for x in window_blocking(result, issue['start'], issue['end']+1))]
        targets = [w for w in targets if any(w[0] <= issue['start'] <= w[1] for issue in hard)]
        for window in targets[:]:
            if indivisible_spans(quality, *window) == [window]:
                statuses[window] = 'indivisible_unit'
                targets.remove(window)
        if not targets:
            break
        if exhausted and not overlimit_round:
            continue
        exhausted = False
        # Pack adjacent damaged sentences into one answer without losing the
        # tail of a batch to the single-request share.
        if not mai_pause_aware and len(targets) > max_windows:
            packed = []
            for a, b in targets:
                if packed and packed[-1][1] == a and b-packed[-1][0] <= 96:
                    packed[-1] = (packed[-1][0], b)
                else:
                    packed.append((a, b))
            targets = packed
        groups = [targets[i:i+max_windows]
                  for i in range(0, len(targets), max_windows)]
        while groups:
            group = groups.pop(0)
            bodies = [_window_body(quality, result, original, left, right, number, marks)
                      for number, (left, right) in enumerate(group, 1)]
            shown.update(_issue_key(x) for x in inspect(quality, result, advisory=True)
                         if any(left <= x['start'] < right for left, right in group))
            for body, (left, right) in zip(bodies, group):
                body['sources'] = [dict(id=span['id'], speaker=span.get('speaker'),
                    start=span.get('start'), end=span.get('end'),
                    content_start=max(span['content_start'], left) - left,
                    content_end=min(span['content_end'], right) - left)
                    for span in source_spans if span['content_start'] < right and left < span['content_end']]
                body['previous_rejections'] = [failure for (a, b), failure in rejected.items()
                                               if a < right and left < b]
                if getattr(quality, "commercial_rules", False):
                    offered_marks = set(body["allowed_boundaries"])
                    if mai_pause_aware:
                        body["pause_spaces"] = [pos for pos in body["pause_spaces"]
                            if quality.measured_edges.get(left+pos, {}).get("gap_ms", 0) >= 180]
                    body["measured_pauses"] = [dict(evidence, offset=pos-left)
                        for pos, evidence in quality.measured_edges.items()
                        if left < pos < right and pos-left in offered_marks]
                if round_number > 1:
                    body['read_only_context'] = dict(before=quality.index.slice(max(0, left-64), left),
                        after=quality.index.slice(right, min(quality.total, right+64)))
                    body['rejected_offsets_in_window'] = sorted({failure['body_range'][0] + edge - left
                        for failure in body['previous_rejections'] for edge in failure.get('boundaries') or ()
                        if any(issue.get('start') == issue.get('end') == failure['body_range'][0]+edge
                               for issue in failure.get('issues', ()))})
                body['indivisible_length_conflicts'] = [[a-left, b-left]
                    for a, b in indivisible_spans(quality, left, right)]
                if round_number == 1 and uses_flash_grouping(snapshot):
                    continue  # Get an independent answer before showing any reference.
                offered = candidate_answer(quality, result, left, right, marks)
                if offered and offered != body['current_boundaries']:
                    offered_full = sorted({x for x in result if not left < x <= right} | {left+x for x in offered})
                    if answer_score(quality, offered_full, left, right) < answer_score(quality, result, left, right):
                        edges = [left, *(left+x for x in offered)]
                        body['reference_answer'] = dict(boundaries=offered, texts=[
                            quality.index.slice(a, b) for a, b in zip(edges, edges[1:])])
            request = dict(index_unit="content_exact_unicode_codepoints",
                           max_characters=quality.max_chars, round=round_number, windows=bodies)
            messages = [dict(role="system", content=(
                "只纠正每个window正文范围内的字幕断点。source_text不可改写，邻文只读。"
                '只返回JSON对象{"windows":[{"id":整数,"boundaries":[整数]}]}，每个window一项。'
                "marked_text是该window的source_text，每个可以换字幕的位置插入了标记‹N›，"
                "N是该window内此位置之前的可计数字符数。boundaries直接抄写所选标记里的数字，不要自己数字数，"
                "严格递增并以total_length结束；没有标记的位置不能换字幕。"
                "保留required_boundaries，不采用illegal_positions和rejected_offsets_in_window。"
                "failed_constraints是当前断点的问题：length超长必须重分；semantic_boundary是词语或依附结构被切开；"
                "dependent_tail是依附前句的短尾巴；dependent_opener是把的、了、吗等依附词放到了下一条开头；"
                "incomplete_expression是拆开了修饰语、谓宾或句尾语气词，excessive_fragmentation是短句切碎。"
                "参照original_short_ranges给出的源句起止偏移，把无停顿的碎片合回完整表达，句末语气词归前句。"
                "只有intact_overhang范围可以超过上限完整保留，其他范围遵守上限。"
                "fragmented是这一段碎片太多，只把没有独立意思的短碎片并进相邻的一条。"
                "current_answer里没有出现在failed_constraints中的断点是已经通过的完整小句边界，必须保留；"
                "被标为short_source的源句可按原句合回，其他已通过的小句只有并成的一条不超过" + str(max(1, int(.7*quality.max_chars))) + "字时才可以去掉，"
                "停顿0.3秒以上的断点一律保留。不要为了减少条数把完整小句并成接近上限的长条。"
                "length超长只在该条内加断点。禁止按字数对半切。先看pause_spaces中已标的停顿空格，"
                "优先完整小句和动宾短语之间，可分三条。若停顿落在短语内部，移到短语外侧。"
                "禁止拆断专名、复合词、定中修饰、助动词和动词、连词和主语。不要停在整个、这个、会、镶在、只是等未完成成分上。"
                "dangling_edge是行末停在要靠下一条才完整的词上：修饰语的“的”（无敌的｜飞飞狐）、"
                "连词或介词（因为｜、把｜）、量词（一出｜漂亮的）、主语代词（你｜会），或下一条以方位词开头"
                "（吞下｜后）；把这个词和它所属的意群放在同一条。"
                "previous_rejections是你之前在这里被拒绝的答案和原因：over_fragmented是条数超过长度需要，"
                "merged_complete_lines是去掉了已经通过的完整小句边界，"
                "new_syntactic_damage是把依附词放到了下一条开头，semantic_or_length_quality是仍切开词语或仍超长，"
                "repeated_rejected_boundaries是重复了被拒绝的答案。不要再返回被拒绝过的boundaries，换一个完整意群的切法。"
                "reference_answer是本地按规则估算的一种切法（boundaries和对应texts），只供参考："
                "它读起来是完整意群就可以直接采用，有更自然的切法就给你的。"
                f"除intact_overhang完整句外，每条{quality.max_chars}个可计数字符以内，是上限不是目标。"
                "按完整意群选点：不拆词和固定短语，不把动词的宾语、量词后的名词、方位数量短语"
                "（上一条）或连词谓语留到下一条，也不把下一句的开头词挂在上一条末尾。"
                "逗号、连接词和短气口不单独触发切分。current_answer是当前结果，可整体重排本window内的断点。"
                + ("逐条比较修改后的整个窗口。保留量词或数量主语和它所属的谓语、修饰语和中心语、上一句的疑问尾。"
                 "measured_pauses 的 offset 是窗口内的标记，时间仅供参考。gap_ms 是相邻字词的实测间隔，"
                 "VAD 和左右语义共同决定是不是气口。不要返回时间戳。"
                 if getattr(quality, "commercial_rules", False) else "")
                + ("MAI 正文里的空格只是文本建议，pause_spaces 只列出有实测支持的点。语义不完整时不要按空格切。"
                   if mai_pause_aware else
                   "source_text里两个汉字之间的空格是已标出的句内停顿。需要换行时优先比较这些位置，保留完整意群。"))),
                dict(role="user", content=json.dumps(request, ensure_ascii=False, separators=(",",":")))]
            try:
                output_reserve = (min(snapshot.max_output_tokens, max(256, 64+48*len(group)))
                                  if mai_pause_aware else QualityRetryBudget.RESERVE_CAP)
                prepare_input(messages, schema=WINDOW_SCHEMA, max_tokens=output_reserve, operation="group")
            except InputBudgetError:
                if len(group) > 1:
                    half = len(group)//2
                    groups[:0] = [group[:half], group[half:]]
                    continue
                statuses[group[0]] = 'input_budget_conflict'
                _record_window(record, budget, batch_index, f"{batch_index}.quality-input", group[0],
                               bodies[0], result, result, quality, 'input_budget_conflict',
                               dispatched=False, round_number=round_number)
                continue
            budget_scope = dict(child_round=round_number) if mai_pause_aware else {}
            reservation = None if refused() else budget.take(
                snapshot.max_output_tokens, batch_index=batch_index, windows=len(group),
                beyond_share=overlimit_round, **budget_scope)
            if reservation is None:
                reason = ('configuration_rejected' if refused() else
                          budget.refusal_reason(batch_index, **budget_scope))
                for window, body in zip(group, bodies):
                    if mai_pause_aware or statuses.get(window) is None:
                        statuses[window] = 'not_allocated'
                    _record_window(record, budget, batch_index, None, window, body, result, result,
                                   quality, statuses[window], dispatched=False, round_number=round_number,
                                   refusal=reason)
                for later in groups:
                    for number, window in enumerate(later, 1):
                        statuses.setdefault(window, 'not_allocated')
                        if mai_pause_aware:
                            statuses[window] = 'not_allocated'
                            body = _window_body(quality, result, original, *window, number, marks)
                            _record_window(record, budget, batch_index, None, window, body, result, result,
                                           quality, statuses[window], dispatched=False,
                                           round_number=round_number, refusal=reason)
                exhausted = True
                break
            max_tokens, timeout = reservation
            request_number += 1
            retry_batch_id = f"{batch_index}.quality-{request_number}"
            if cancel_check():
                raise CancelledError("断句纠错已取消。")
            started = time.perf_counter()
            diagnostics, response, answers, errors = {}, "", {}, {}
            failure = None
            record('pipeline_work_progress', work_id=f'grouped:{retry_batch_id}', label='断句：局部重试',
                   phase='grouping_quality_retry', state='running', done=0, total=1, batch_index=batch_index)
            try:
                policy = replace(snapshot.timeout_policy, connect=min(timeout,snapshot.timeout_policy.connect),
                    read_idle=min(timeout,snapshot.timeout_policy.read_idle), total=timeout,
                    queue=min(timeout,snapshot.timeout_policy.queue))
                # From the third round a little temperature lets an answer
                # that repeated itself at 0 change; every answer is still gated.
                response = provider.complete(messages, stage="grouped", operation_kind="group",
                    batch_index=retry_batch_id, max_tokens=max_tokens,
                    temperature=0. if round_number < 3 else .4,
                    timeout=timeout, _timeout_policy=policy, request_diagnostics=diagnostics,
                    cancel_check=lambda: cancel_check() or refused(), enable_thinking=snapshot.enable_thinking,
                    thinking_protocol=snapshot.thinking_protocol, response_format={"type":"json_object"},
                    json_schema=WINDOW_SCHEMA, structured_retry_system_prompt=None,
                    structured_retry_max_tokens=())
                answers, errors = _parse_windows(response, bodies)
            except Exception as exc:
                from ..providers.provider_diagnostics import redact_diagnostics
                diagnostics['error'] = redact_diagnostics(str(exc))
                failure = classify_request_error(exc) if not isinstance(exc, (ValueError, TypeError)) else 'parse_failure'
                if failure == "cancelled" and refused() and not cancel_check():
                    failure = 'configuration_rejected'
                if failure == "cancelled" or isinstance(exc, CancelledError):
                    record('pipeline_work_progress', work_id=f'grouped:{retry_batch_id}',
                           label='断句：局部重试已取消', phase='grouping_quality_retry', state='cancelled',
                           done=0, total=1, batch_index=batch_index)
                    raise
            finally:
                budget.settle(max_tokens, diagnostics.get("completion_tokens") or max_tokens)
            improved_any = False
            for window, body in zip(group, bodies):
                left, right = window
                before = list(result)
                cuts = answers.get(body["id"])
                if failure is not None:
                    status, reason = 'request_failed', failure
                elif cuts is None:
                    status, reason = 'no_answer', errors.get(body["id"], 'window_missing_in_response')
                else:
                    candidate = sorted({x for x in result if not left < x <= right} | {left+x for x in cuts})
                    # A pick between marks goes to the nearest mark; a cut one or
                    # two characters off a word edge is a count miss (2026-11-22).
                    candidate, off_marks = place_on_marks(
                        candidate, marks, left=left, right=right, immutable=guarded_edges, quality=quality)
                    if off_marks:
                        record('grouping_boundary_snapped', batch_index=batch_index, rule='nearest_offered_mark',
                               moves=[dict(model=a, final=b) for a, b in off_marks])
                    candidate, _moves = snap_offset_errors(quality, candidate, left=left, right=right,
                                                           record=record, batch_index=batch_index)
                    # A protected cut the answer dropped is put back, as for the first answer.
                    candidate = sorted(set(candidate) | {x for x in quality.required if left < x < right})
                    window_cuts = [x for x in candidate if left < x <= right]
                    score = answer_score(quality, candidate, left, right)
                    local_issues = [x for x in inspect(quality, candidate, advisory=True)
                                    if left <= x["start"] < right]
                    hard_issues = [x for x in inspect(quality, candidate) if left <= x["start"] < right]
                    old_issues = [x for x in inspect(quality, result, advisory=True) if left <= x["start"] < right]
                    original_score = answer_score(quality, result, left, right)
                    regression = correction_regression(quality, result, candidate, left, right)
                    if (regression and len(window_cuts) > 1 and not any(left < e < right for e in result)
                            and quality.length_cost(left, right) > quality.max_chars
                            and any(correction_seam(quality, left, e, right)[0] for e in window_cuts[:-1])):
                        damaged_splits[window] = (window_cuts, regression)
                    if not regression and (window not in best or score < best[window][0]):
                        best[window] = (score, window_cuts)
                    previous = rejected.get(window, {})
                    local_candidate = [edge-left for edge in candidate if left < edge <= right]
                    if local_candidate == previous.get('boundaries'):
                        status, reason = 'rejected_by_gate', 'repeated_rejected_boundaries'
                        stubborn.add(window)
                    elif candidate == result:
                        status = 'unchanged_with_violations' if local_issues else 'unchanged'
                        reason = status
                    elif regression:
                        status, reason = 'rejected_by_gate', regression
                    elif score >= original_score:
                        status, reason = 'rejected_by_gate', 'window_quality_not_improved'
                    elif (len(hard_issues) > 0 and len(hard_issues) >= sum(x['kind'] in HARD_KINDS for x in old_issues)
                          or len(local_issues) > len(old_issues)
                          and not any(x['kind'] in HARD_KINDS for x in old_issues)):
                        # A changed answer must pass the hard gate and may not
                        # add advisory risks (POS tags can be wrong: 更新/d).
                        status, reason = 'rejected_by_gate', 'semantic_or_length_quality'
                    else:
                        status = 'improved_pending' if hard_issues else 'improved'
                        reason = 'remaining_quality_issues' if hard_issues else 'quality_validated'
                    if (status == 'rejected_by_gate' and reason != 'repeated_rejected_boundaries'
                            and any(x['kind'] == 'length' for x in window_blocking(result, left, right))
                            # 2026-12-23: a line over twice the limit (75 characters
                            # in one) is worse than one weak cut among its eight.
                            and (oversized(quality, result, left, right)
                                 and regression == "new_window_semantic_damage"
                                 or not any(left < e < right for e in result)
                                 and quality.length_cost(left, right) > quality.max_chars
                                 and regression != "new_short_display_fragment"
                                 and readable_split(quality, window_cuts, left, right)
                                 or regression in {"", "new_short_display_fragment", "over_fragmented",
                                                   "merged_complete_lines"}
                                 and not any(x['kind'] in {'semantic_boundary', 'incomplete_expression',
                                                           'dependent_opener', 'dangling_edge', 'word_or_dependency_split'}
                                             and x not in old_issues for x in local_issues)
                                 and not any(correction_seam(quality, left, e, right)[0]
                                             for e in window_cuts[:-1]))
                            and not window_blocking(candidate, left, right)
                            and (window not in usable or score < usable[window][0])):
                        # 2026-12-07: refused on score, but it leaves nothing over the
                        # limit and breaks no protected edge or confirmed term. It is
                        # asked again with the reason; if no better answer comes, this
                        # one stands (a local split used to replace it).
                        usable[window] = (score, window_cuts, reason, readable_split(quality, window_cuts, left, right)
                                          and any(correction_seam(quality, left, e, right)[0]
                                                  for e in window_cuts[:-1]))
                    if status in {'improved', 'improved_pending'}:
                        result = candidate
                        improved_any = True
                        if receipts is not None and not hard_issues:
                            receipts.append(dict(content_start=left, content_end=right,
                                origin='ai_targeted_correction',
                                before=[x for x in before if left < x <= right],
                                after=[x for x in candidate if left < x <= right],
                                retry_batch_id=retry_batch_id))
                if status in {'rejected_by_gate', 'unchanged_with_violations', 'no_answer', 'request_failed'}:
                    rejected[window] = dict(body_range=[left, right], boundaries=cuts, reason=reason,
                        issues=local_issues if cuts is not None and failure is None else [])
                # A previously adopted answer can remain the best answer, while
                # this individual request made no change.
                if not (status in {'unchanged', 'unchanged_with_violations'}
                        and statuses.get(window) in {'improved', 'improved_pending'}):
                    statuses[window] = status
                _record_window(record, budget, batch_index, retry_batch_id, window, body, before, result,
                               quality, status, dispatched=True, round_number=round_number, reason=reason,
                               elapsed=time.perf_counter()-started, response=response, diagnostics=diagnostics,
                               reserve=max_tokens, candidate=None if cuts is None else
                               sorted({x for x in before if not left < x <= right} | {left+x for x in cuts}))
            record('pipeline_work_progress', work_id=f'grouped:{retry_batch_id}',
                   label='断句：局部重试有改善' if improved_any else '断句：局部重试未变化',
                   phase='grouping_quality_retry', state='completed', done=1, total=1,
                   batch_index=batch_index, windows=len(group),
                   review_required=bool(inspect(quality, result)), request_dispatched=True)
    def adopt_refused(weak):
        nonlocal result
        for (left, right), (score, window_cuts, gate_reason, is_weak) in sorted(usable.items()):
            if (is_weak != weak or left not in {0, *result} or right not in result
                    or not any(x['kind'] == 'length' for x in window_blocking(result, left, right))):
                continue
            candidate = sorted({x for x in result if not left < x <= right} | set(window_cuts))
            if window_blocking(candidate, left, right):
                continue
            before = [x for x in result if left < x <= right]
            result = candidate
            statuses[(left, right)] = 'ai_best_answer'
            if receipts is not None:
                receipts.append(dict(content_start=left, content_end=right, origin='ai_targeted_correction',
                                     before=before, after=window_cuts, retry_batch_id=f'{batch_index}.overlimit'))
            record('grouping_gate_overruled', batch_index=batch_index, content_start=left, content_end=right,
                   before=before, after=window_cuts, gate_reason=gate_reason,
                   rule='ai_answer_resolves_blocking_issues')
    adopt_refused(weak=False)
    # After its rounds the AI's best answer stands wherever it beats what is
    # there; the ASR sentence is no longer the fallback (user, 2026-11-22).
    for (left, right), (score, window_cuts) in sorted(best.items()):
        if statuses.get((left, right)) == 'improved' or left not in {0, *result} or right not in result:
            continue
        candidate = sorted({x for x in result if not left < x <= right} | set(window_cuts))
        if (candidate == result or correction_regression(quality, result, candidate, left, right)
                or score >= answer_score(quality, result, left, right)):
            continue
        before = [x for x in result if left < x <= right]
        result = candidate
        statuses[(left, right)] = 'ai_best_answer'
        if receipts is not None:
            receipts.append(dict(content_start=left, content_end=right, origin='ai_targeted_correction',
                                 before=before, after=window_cuts, retry_batch_id=f'{batch_index}.best'))
        record('grouping_ai_best_answer', batch_index=batch_index, content_start=left, content_end=right,
               before=before, after=window_cuts, score=list(score))
    # Last resort for a rejected *split*, never for a missing answer or
    # an untouched ASR sentence. Do not change a successful later retry.
    for (left, right), (rejected_cuts, reason) in sorted(damaged_splits.items()):
        before = [e for e in result if left < e <= right]
        if left not in {0, *result} or before not in ([right], rejected_cuts):
            continue
        proposal = candidate_answer(quality, result, left, right, marks)
        if not proposal or len(proposal) < 2:
            continue
        cuts = [left+x for x in proposal]
        if not all(correction_seam(quality, left, e, right)[1] for e in cuts[:-1]):
            continue
        candidate = sorted((set(result) - set(before)) | set(cuts))
        if (correction_regression(quality, result, candidate, left, right)
                or window_blocking(candidate, left, right)
                or any(quality.duration(a, b) > quality.max_seconds
                       for a, b in zip([left, *cuts], cuts))):
            continue
        result = candidate
        statuses[(left, right)] = 'local_phrase_alignment'
        receipt = dict(content_start=left, content_end=right, origin='local_phrase_alignment',
                       before=before, rejected=rejected_cuts, after=cuts, reason=reason,
                       requires_review=any(long_relative_clause(quality, left, e, right) for e in cuts[:-1]))
        if receipts is not None:
            receipts.append(receipt)
        record('grouping_phrase_alignment', batch_index=batch_index, **receipt)
    adopt_refused(weak=True)   # a line ending in 的 only where nothing better was found
    return result


def _issue_key(issue):
    return (issue['kind'], issue.get('reason'), issue['start'], issue['end'])


# 2026-11-22 (user: failed ranges go back to the AI until they succeed): two
# rounds left 196 ranges on the ASR sentence. Each round is one request per
# batch carrying all of its failing windows.
MAX_QUALITY_ROUNDS = 1
# 2026-12-07 (user: no local split; ask the AI again with the exact reason):
# one more round for lines still over the limit only; after it, an AI answer that
# ends the over-limit line stands even if the score gate refused it.
OVERLIMIT_REPAIR_ROUNDS = 1


def _record_window(record, budget, batch_index, retry_batch_id, window, body, before, after, quality,
                   status, *, dispatched, round_number, reason=None, refusal=None, elapsed=0.,
                   response="", diagnostics=None, reserve=0, candidate=None):
    from .ai_boundary_policy import inspect
    left, right = window
    diagnostics = diagnostics or {}
    old_positions = [x for x in before if left < x <= right]
    new_positions = [x for x in after if left < x <= right]
    changed = old_positions != new_positions
    if not changed and status in {'improved', 'improved_pending'}:
        status = 'unchanged_with_violations' if reason == 'unchanged_with_violations' else 'unchanged'
    outcome = {'improved': 'improved', 'improved_pending': 'improved_pending', 'unchanged': 'unchanged',
               'unchanged_with_violations': 'unchanged_with_violations'}.get(status, 'rejected')
    if dispatched:
        budget.record_outcome(outcome)
    else:
        budget.record_outcome(status)
    candidate = before if candidate is None else candidate
    from hashlib import sha256
    from .grouping_quality import QUALITY_VERSION
    record("grouping_quality_retry", batch_index=batch_index, rule="bounded_ai_quality_correction",
        policy=QUALITY_VERSION, index_unit="content_exact_unicode_codepoints",
        source_text_sha256=sha256(quality.index.text.encode("utf-8")).hexdigest(),
        retry_batch_id=retry_batch_id, parent_batch_id=batch_index, request_dispatched=dispatched,
        round=round_number, window_id=body.get("id"), status=status, budget_refusal=refusal,
        content_start=left, content_end=right, original_boundaries=body["current_boundaries"],
        candidate_boundaries=[x-left for x in candidate if left < x <= right],
        old_positions=old_positions, new_positions=new_positions,
        before=list(body["current_answer"]),
        after=[quality.index.slice(a,b) for a,b in zip([left,*[x for x in after if left < x < right]],
               [*[x for x in after if left < x < right],right])],
        accepted=changed and status in {'improved', 'improved_pending'},
        improved=changed and status in {'improved', 'improved_pending'}, outcome=outcome,
        review_required=bool([x for x in inspect(quality, after, advisory=True) if left <= x["start"] < right]),
        reason=reason or status, output_token_reserve=reserve,
        elapsed_ms=round(elapsed*1000,3), response_length=len(response or ""),
        finish_reason=diagnostics.get("finish_reason"), error=diagnostics.get('error'),
        completion_tokens=diagnostics.get("completion_tokens"))


def split_request_source(segment, build_messages, *, schema, max_tokens, tokens=(),
                         global_start=0, context_before="", context_after=""):
    """Slice a singleton only after its actual serialized request fails budget.

    Each child retains source identity, global countable and raw spans, words,
    speaker and source-seconds. Context is outside the owned body. The caller
    reconciles the request seams against the original full source afterwards.
    """
    from .grouping_quality import quality_for_segments
    from ..providers.provider_input_budget import prepare_input, InputBudgetError
    quality = quality_for_segments([segment],tokens)
    index = quality.index
    children = []
    start = 0

    def child_at(left,right):
        child = copy.copy(segment)
        child.caption_arbitration = dict(segment.caption_arbitration)
        child.segment_id = f"{segment.segment_id}@{left}:{right}"
        child.text = index.slice(left,right)
        child.start = max(segment.start, quality.units[left].start)
        child.end = min(segment.end, max(child.start+.001,quality.units[right-1].end))
        # Preserve existing valid observations, never manufacture word evidence
        # from the display estimates used to determine the coarse envelope.
        child.words = [w for w in child.words if child.start <= w.start < w.end <= child.end+.001]
        child.caption_arbitration["grouping_request_source"] = dict(
            source_id=segment.segment_id, content_start=left,content_end=right,
            global_content_start=global_start+left, global_content_end=global_start+right,
            raw_start=index.raw_edges[left],raw_end=index.raw_edges[right],
            source_start=segment.start,source_end=segment.end,
            original_text=segment.text, time_domain="source_seconds",
            index_unit="content_exact_unicode_codepoints")
        child.caption_arbitration["grouping_read_only_context"] = dict(
            before=(context_before+index.slice(max(0,left-32),left))[-96:],
            after=(index.slice(right,min(quality.total,right+32))+context_after)[:96])
        child.caption_arbitration["grouping_request_allowed"] = sorted({right-left} | {
            x-left for x in quality.allowed if left < x < right})
        return child

    while start < quality.total:
        low, high = start+1, quality.total
        fitting = start
        while low <= high:
            middle = (low+high)//2
            child = child_at(start,middle)
            try:
                prepare_input(build_messages([child]), schema=schema,
                              max_tokens=max_tokens, operation="group")
                fitting, low = middle, middle+1
            except InputBudgetError:
                high = middle-1
        if fitting <= start:
            raise ValueError("请求固定协议和最小正文仍超过输入预算。")
        legal = [x for x in quality.allowed if start < x <= fitting]
        if fitting == quality.total:
            end = fitting
        elif legal:
            # Prefer a nearby actual pause/phrase boundary, without allowing
            # an attractive distant pause to waste most of the request budget.
            near = [x for x in legal if x >= max(start+1,fitting-64)] or legal[-1:]
            end = max(near,key=lambda x:(quality.pauses.get(x,0.)*60+
                (8 if x in quality.restarts else 0)-(5 if x in quality.awkward else 0)-.1*(fitting-x)))
        else:
            # An indivisible name may exceed the request budget itself. It is
            # still submitted in owned request pieces; the seam is not adopted
            # as a subtitle cut and the final quality gate reports its conflict.
            end = fitting
        child = child_at(start,end)
        # Check again including the exact final context and mapping overhead.
        prepare_input(build_messages([child]),schema=schema,max_tokens=max_tokens,operation="group")
        children.append(child)
        start = end
    if "".join(c.text for c in children) != segment.text:
        raise ValueError("请求切块未完整重建原始正文。")
    return children
