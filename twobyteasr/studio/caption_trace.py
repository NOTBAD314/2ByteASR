"""Read one published caption without running recognition or replaying decisions."""
from collections.abc import Mapping
from dataclasses import dataclass

from ..projects.document_read import read_lookup, read_value
from ..projects.recognition_provenance import caption_sources
from ..subtitle_rules.subtitle_translation import read_records, container_target
from ..subtitle_rules.current_issues import DECISIONS
from ..subtitle_rules.listen_candidates import _ID
from ..glossary.proofread_rules import DECISIONS_KEY
from ..glossary.proofread_retention import REVIEW_KEY
from ..recognition.transcript_evidence import evidence_occurrences
from ..recognition.timing_review import acoustic_label, interval_ms, recorded_words, unmatched_windows
from ..recognition.word_ownership import inferred_edge
from ..recognition.word_timing_provenance import (
    ACOUSTIC_TIME, ALIGNED_TIME, MODEL_TIME, WEBSITE_ONSET, with_alignment_edges,
)


@dataclass(frozen=True)
class Stage:
    name: str
    detail: str
    value: str | None = None
    layer: str = 'original'
    audio_ms: int | None = None
    reference: str = ""
    word_starts: tuple = ()
    compare: str | None = None


@dataclass(frozen=True)
class Trace:
    identity: tuple
    original: str
    translation: str
    target: str
    stages: tuple


def mapping(value):
    return value if isinstance(value, Mapping) else {}


def rows(value):
    return [r for r in value if isinstance(r, Mapping)] if isinstance(value, (tuple, list)) else []


def word_time(word):
    bounds = interval_ms(word)
    if bounds is None:
        return '无有效时间记录'
    a, b = bounds
    if 'start_ms' in word:
        return f'{a}–{b} ms'
    return f'{a/1000:.3f}–{b/1000:.3f} 秒'


def _word_stage(name, ref, title, values, audio, *, measured):
    words = rows(values)
    lines = [title]
    starts = []
    for word in words:
        bounds = interval_ms(word)
        token = str(word.get('text') or word.get('word') or '').replace('\n', ' ').replace('\r', ' ')
        guess = word.get('source') in ('paraformer-distributed', 'whisper-timeline')
        guessed_start = guess or inferred_edge(word, 'start')
        guessed_end = guess or inferred_edge(word, 'end')
        suffix = ('（起止推算）' if guessed_start and guessed_end else '（起点推算）' if guessed_start
                  else '（终点推算）' if guessed_end else '')
        if measured and word.get("end_basis") == ACOUSTIC_TIME:
            suffix += '（终点按原音静音边界修正）'
        lines.append(f"{token}   {word_time(word)}{suffix}")
        starts.append(bounds[0] if bounds and measured and not guessed_start else None)
    if not words:
        lines.append('无逐字记录')
    return Stage(name + ' · ' + ref, '\n'.join(lines), audio_ms=audio, reference=ref,
                 word_starts=tuple(starts) if any(p is not None for p in starts) else ())


def _timing_stages(row, ref, audio):
    arb = mapping(row.get('caption_arbitration'))
    source = mapping(arb.get('provider_source'))
    timing = mapping(arb.get('word_timing'))
    words, kind = recorded_words(row)
    title = acoustic_label(kind)
    if kind == MODEL_TIME and mapping(arb.get('paraformer_pause')).get('words_usable'):
        title = '分窗复听实测词时'
    fire = mapping(arb.get('firered_pause'))
    if kind == MODEL_TIME and fire.get('original_ctc'):
        title = 'FireRed 实测词时 · 个别终点按原音修正'
    producer = source.get('timestamp_source') or timing.get('timestamp_source') or row.get('final_timing_owner')
    if producer:
        title += ' · ' + str(producer)
    if timing.get('display_subdivision'):
        title += ' · 词内拆字为推算'
    if arb.get('ambiguous_speaker_timing'):
        title += ' · 有重叠说话人，未借用其他人的字时'
    if arb.get('paraformer_cif_projection'):
        title += ' · 原始时间槽不能逐一对应，需听校'
    if fire.get("estimated_window") and kind != ALIGNED_TIME:
        title = 'FireRed 未能对齐 · 窗口内推算，需听校'
    elif not words:
        title = '无可核实的逐字记录'
    yield _word_stage('逐字来源', ref, title, words, audio,
                      measured=kind in (ALIGNED_TIME, MODEL_TIME, ACOUSTIC_TIME, WEBSITE_ONSET))
    if arb.get('unassigned_word_times'):
        yield _word_stage('范围外的词时', ref, '不在本句范围内，未采用', arb['unassigned_word_times'],
                          None, measured=False)
    if kind == ALIGNED_TIME and source.get('valid_word_times'):
        yield _word_stage('原始词时', ref, '识别原始实测词时 · 对齐前', source['valid_word_times'],
                          audio, measured=True)
    acoustic = rows(arb.get('acoustic_words'))
    if acoustic and kind != ALIGNED_TIME and acoustic != words:
        aligned = all(w.get('model') == 'qwen3_forced_aligner' for w in acoustic)
        heading = '重新对齐' if aligned else '独立声学参考 · 非正文'
        yield _word_stage('对齐证据', ref, heading, acoustic, audio, measured=True)
    if fire.get('original_ctc'):
        yield _word_stage('原始词时', ref, 'FireRed 原始 CTC · 静音修正前', fire['original_ctc'],
                          audio, measured=True)
    conflict = mapping(fire.get('estimated_window')).get('conflicting_words')
    if conflict:
        yield _word_stage('未采用的词时', ref, 'FireRed 词表与原句不一致 · 保留识别原文',
                          conflict, audio, measured=False)
    if fire.get('unverified_words'):
        yield _word_stage('未核实的词时', ref, 'FireRed 缺少逐词实测凭据', fire['unverified_words'],
                          audio, measured=False)
    pause = mapping(arb.get('paraformer_pause'))
    if pause.get('original_cif'):
        yield _word_stage('原始字时', ref, 'Paraformer 原始 CIF · 与长静音冲突，供核查',
                          pause['original_cif'], audio, measured=True)
    if pause.get('local_text'):
        status = '采用分窗词时' if pause.get('words_usable') else '分窗词时未采用，保留原文'
        yield _word_stage('分窗复听', ref, f"{status} · {pause['local_text']}", pause.get('local_cif'),
                          audio, measured=bool(pause.get('words_usable')))
    for a, b, text in unmatched_windows(arb):
        label = 'FireRed 重叠窗未对齐' if fire.get('unmatched_windows') else '分窗疑似漏句'
        yield Stage(label, f'识别范围 · {a}–{b} ms\n{text}\n未采用，请听原音确认。',
                    audio_ms=a, reference=ref)


def inspect_caption(project, key):
    cue = read_lookup(project).get(key)
    if cue is None:
        raise KeyError(key)

    def bank(name):
        return mapping(read_value(project, 'studio_state', name))

    spans = mapping(read_value(project, 'generation_metadata', 'segmentation_source_spans'))
    links = mapping(spans.get('cues'))
    entry = mapping(links.get(key))
    parts = rows(entry.get('parts'))
    sources = caption_sources(project, cue, links)
    stages = []
    add = stages.append
    complete = []
    glossary, decisions = [], []
    receipts = mapping(read_value(project, 'generation_metadata', 'asr_replacement_receipts'))
    for provisional, receipt in receipts.items():
        receipt = mapping(receipt)
        finals = receipt.get('final_ids')
        if isinstance(finals, (tuple, list)) and key in finals:
            detail = (f"{provisional} → {', '.join(map(str, finals))}\n"
                      f"来源段 · {receipt.get('source_ids')}\n"
                      f"{receipt.get('status', '无记录')} · {receipt.get('basis', '无记录')}")
            add(Stage('临时识别映射', detail))
    segments = [ref for ref in sources if ref.startswith('segment:') or ':segment:' in ref]
    for ref, owners in sources.items():
        row = mapping(project.asr_evidence.get(ref))
        arb = mapping(row.get('caption_arbitration'))
        provider = mapping(arb.get('provider_source'))
        inputs = mapping(arb.get('independent_input_evidence'))
        raw = provider.get('raw_sentence_text') or inputs.get('primary') or row.get('moss_text')
        start = row.get('start_ms')
        audio = start if type(start) is int and 0 <= start < 10**11 else None
        if ref.startswith('cue-align:') or row.get('cue_alignment'):
            heading = '重新对齐 · ' + str(row.get('final_timing_owner') or '对齐模型未记录')
            aligned = with_alignment_edges(row, rows(row.get('words')))
            add(_word_stage('逐字对齐', ref, heading, aligned, audio, measured=True))
            continue
        owned = [p for p in parts if 'segment:' + str(p.get('source_id')) == ref]
        text = row.get('text')
        whole = len(owned) == 1 and isinstance(text, str) and (
            owned[0].get('char_start'), owned[0].get('char_end'), owned[0].get('raw_text')
        ) == (0, len(text), text)
        safe = (len(segments) == len(owners) == 1 and ref.startswith('segment:') and isinstance(raw, str) and raw.strip()
                and (whole or not parts and cue.original_text == text and bool(text))
                and cue.start_ms == start and cue.end_ms == row.get('end_ms'))
        basis = '断句切片' if owned else '关联证据（可能仅时间重叠）'
        if safe and not owned:
            basis = '单一关联段 · 工程原文及时间一致'
        info = [f'{basis} · {ref} → {"、".join(owners)}', f'原始 ASR · {raw or "无记录"}',
                f'证据段 · {text or "无记录"}']
        for label, field in [('FireRed', 'firered_text'), ('Qwen', 'qwen_text')]:
            if row.get(field):
                info.append(f'{label} · {row[field]}')
        if all(isinstance(row.get(k), str) and 0 < len(row[k]) <= 512
               for k in ('text', 'firered_text', 'qwen_text')):
            for span, old, new, _, model in evidence_occurrences(text, row['firered_text'], row['qwen_text']):
                info.append(f'当前对照 {model} {span} · {old} → {new}（非采纳记录）')
        if audio is not None:
            info.append(f'原音起点 · {audio} ms')
        if row.get('primary_source'):
            info.append('识别来源 · ' + str(row['primary_source']))
        if arb.get('decoder_window'):
            info.append(f"解码输入范围（秒） · {arb['decoder_window']}")
        if interval_ms(row):
            info.append(f"原段 · {word_time(row)}   当前字幕 · {cue.start_ms}–{cue.end_ms} ms")
        add(Stage('原始 ASR · ' + ref, '\n'.join(info), raw if safe else None, audio_ms=audio,
                  reference=ref, compare=raw if isinstance(raw, str) and raw and not safe else None))
        stages.extend(_timing_stages(row, ref, audio))
        polish = mapping(arb.get('terminology_polish'))
        draft = polish.get('analysis_final_text')
        if isinstance(draft, str) and draft.strip() and draft != (polish.get('final_text') or text):
            # A validated analysis is still a proposal. It cannot be restored
            # wholesale, especially after the source was split or merged.
            add(Stage('校对差异 · ' + ref, '分析稿 · 仅供核对，采用请到校对页\n' + draft,
                      audio_ms=audio, reference=ref, compare=draft))
        for kind, title in [('proposed_edits', '建议'), ('delivered_aliases', '已交付别名'),
                            ('accepted_edits', '流程接受'), ('rejected_edits', '流程拒绝')]:
            for item in rows(polish.get(kind)):
                glossary.append(f"{ref} {title} · {item.get('from', '?')} → {item.get('to', '?')}")
        for field, title in [('input_text', '校对前'), ('final_text', '校对后')]:
            value = polish.get(field)
            if isinstance(value, str) and value:
                add(Stage(title + ' · ' + ref, value, value if whole and safe else None,
                          audio_ms=audio, reference=ref, compare=value))
    if not segments:
        add(Stage('原始 ASR', '无记录'))
        add(Stage('逐字来源', '无记录'))
    detail = []
    for part in parts:
        a, b, raw = (part.get(k) for k in ('char_start', 'char_end', 'raw_text'))
        ref = 'segment:' + str(part.get('source_id'))
        text = mapping(project.asr_evidence.get(ref)).get('text')
        valid = (type(a) is int and type(b) is int and isinstance(text, str)
                 and 0 <= a < b <= len(text) and text[a:b] == raw
                 and part.get('index_unit', spans.get('index_unit', 'python_unicode_codepoint')) == 'python_unicode_codepoint')
        if valid:
            complete.append(raw)
        detail.append(f'{ref} [{a}, {b}) · {raw or "无记录"}' + ('' if valid else '（无法核对）'))
    shared = any(len(ids) > 1 for ids in sources.values())
    joined = ''.join(complete)
    if not isinstance(entry.get('parts'), (list, tuple)) or len(complete) != len(entry['parts']):
        joined = ''
    if shared and any(p.get('char_start') == 0 and p.get('raw_text') ==
                      mapping(project.asr_evidence.get('segment:' + str(p.get('source_id')))).get('text')
                      for p in parts):
        joined = ''
    for record in bank('segmentation_review_records').values():
        record = mapping(record)
        if isinstance(record.get('cue_ids'), (list, tuple)) and key in record['cue_ids']:
            detail.append(f"断句复核 · {record.get('status', '无记录')}  {record.get('reason', '')}")
            if mapping(record.get('resolution')).get('basis') == 'user_confirmation':
                detail.append('人工确认断句')
    if detail:
        detail.insert(0, '断句来源 · ' + str(entry.get('origin') or '无记录'))
    add(Stage('断句 · 来源切片', '\n'.join(detail) or '无记录',
              joined if joined and len(complete) == len(parts) and joined == cue.original_text else None))
    if isinstance(cue.original_text, str) and cue.original_text:
        add(Stage('工程原文基线', cue.original_text + '\n工程保留的文字，可能经过拆分或合并。',
                  cue.original_text if not shared or joined == cue.original_text else None))
    review = mapping(mapping(bank(REVIEW_KEY).get('rows')).get(key))
    if isinstance(review.get('base'), str) and review.get('base') and review.get('layer') == 'original':
        add(Stage('校对原稿', review['base'], review['base'] if not shared else None))
    for item in rows(review.get('issues')):
        glossary.append(f"{review.get('layer', 'original')} · {item.get('original', '?')} → "
                        f"{item.get('replacement', '?')}  {item.get('reason', '')}（建议）")
    add(Stage('词库与建议', '\n'.join(glossary) or '无记录'))
    for item in rows(bank(DECISIONS_KEY).get(key)):
        state = item.get('state', '?')
        label = '已忽略 (ignored)' if state == 'ignored' else state
        decisions.append(f"{label} · {item.get('original', '?')} → {item.get('replacement', '?')}")
    add(Stage('校对决定', '\n'.join(decisions) or '无记录'))
    record = mapping(read_records(project).get(key))
    render = mapping(read_value(project, 'generation_metadata', 'translations')).get(key, '')
    cleared = record.get('cleared') is True and record.get('origin') == 'manual'
    translation = '' if cleared else render or record.get('text') or ''
    target = container_target(project)
    note = '人工留空' if cleared else translation or '无记录'
    add(Stage('翻译 · ' + target, f"{note}\n来源 · {record.get('origin') or '无记录'}"
              f"   状态 · {record.get('status') or '无记录'}\n输入 · {record.get('source_text') or '无记录'}", layer='translation'))
    for item in rows(record.get('previous')):
        value = item.get('text')
        if isinstance(value, str) and value.strip():
            add(Stage('历史译文', f"{item.get('origin', '?')} · {item.get('updated_at', '')}\n{value}",
                      value if item.get('target', target) == target else None, 'translation'))
    manual = bank('manual_caption_text').get(key)
    confirmation = bank('review_confirmations').get(key)
    if confirmation:
        add(Stage('人工确认记录', str(confirmation)))
    add(Stage('人工原文', manual if isinstance(manual, str) and manual else '无记录'))
    for identity, saved in bank(DECISIONS).items():
        match = _ID.match(identity) if isinstance(identity, str) else None
        if not match or not isinstance(saved, Mapping) or saved.get('made_by') != 'user':
            continue
        values = saved if match[2] == key else mapping(saved.get('neighbour'))
        if match[2] != key and values.get('cue_id') != key:
            continue
        after = values.get('text_after')
        add(Stage('人工听校', f"{saved.get('decision', '?')} · {saved.get('made_at', '')}\n"
                  f"{values.get('text_before', '?')} → {after or '无记录'}",
                  after if isinstance(after, str) and after.strip() and saved.get('decision') != 'skip' else None))
    if not any(s.name == '人工听校' for s in stages):
        add(Stage('人工听校', '无记录'))
    return Trace((key, cue.start_ms, cue.end_ms, cue.speaker_id, project.project_id, repr(record), render), cue.text,
                 translation, target, tuple(stages))
