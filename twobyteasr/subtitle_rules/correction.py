"""correction stage implementation extracted from subtitle_core.

This module re-exports the JSON parsing helpers and the split implementations: the cloud proofreading itself is in
polishing.py, the local safety rules in correction_safety.py and the term
mappings in glossary/domain_terms.py.  tests/test_module_layout.py keeps the
re-exports stable.
"""

from ..recognition.pipeline_compat import legacy_attribute as __getattr__
from twobyteasr.subtitle_rules.text_similarity import levenshtein, phonetic_text

__all__ = [
    'ASR_CONSENSUS_MIN_SIMILARITY',
    'ASR_CONSENSUS_PROTECTED_PHRASES',
    'MOSS_TERM_STABILITY_MIN_SEGMENTS',
    'MOSS_TERM_STABILITY_MIN_CHARS',
    'MOSS_TERM_STABILITY_MAX_CHARS',
    'MOSS_DOMAIN_TERM_SUFFIXES',
    'MOSS_TERM_STABILITY_STOPWORDS',
    'GLOBAL_DOMAIN_TERM_SUFFIXES',
    'split_boundary_cohesion_term',
    'split_items_for_api',
    'extract_json_object_text',
    'parse_qwen_object',
    'parse_qwen_json',
    'levenshtein',
    'phonetic_text',
    'select_relevant_game_lexicon_terms',
    'apply_title_profile_aliases',
    'repair_with_user_glossary_terms',
    'collect_stable_moss_term_candidates',
    'collect_global_term_disputes',
    '_public_https_url',
    'verify_term_source_urls',
    'discover_global_domain_term_mappings',
    'apply_global_domain_term_mappings',
    'asr_consensus_similarity',
    'reference_consensus_edits',
    'apply_reference_consensus_corrections',
    'reference_differences_are_compatible',
    'consensus_candidate_is_safe',
    'build_asr_difference_hints',
    'build_gacha_quantity_hints',
    'build_gacha_term_hints',
    'build_strong_reference_consensus_hint',
    'hinted_quantity_change_is_supported',
    'hinted_domain_term_change_is_supported',
    'nearby_glossary_candidates',
    'normalize_asr_supports',
    'correction_is_safe',
    'decompose_broad_edit',
    'find_unique_patch_span',
    'broad_consensus_support_count',
    'apply_correction_edits',
    'call_correction_api',
    'boundary_overlap_length',
    'trim_content_suffix',
    'trim_content_prefix',
    'repair_introduced_boundary_duplicates',
    'apply_final_segment_boundary_dedup',
    'filter_untrusted_polished_text',
    'polish_subtitles',
]

from .correction_payload import (
    split_boundary_cohesion_term, _rows_for_the_next_batch, split_items_for_api, _decode_json_value,
    extract_json_object_text, parse_qwen_object, parse_qwen_json,
)


from twobyteasr.glossary.domain_terms import (
    ASR_CONSENSUS_MIN_SIMILARITY,
    ASR_CONSENSUS_PROTECTED_PHRASES,
    GLOBAL_DOMAIN_TERM_SUFFIXES,
    MOSS_DOMAIN_TERM_SUFFIXES,
    MOSS_TERM_STABILITY_MAX_CHARS,
    MOSS_TERM_STABILITY_MIN_CHARS,
    MOSS_TERM_STABILITY_MIN_SEGMENTS,
    MOSS_TERM_STABILITY_STOPWORDS,
    _public_https_url,
    apply_title_profile_aliases,
    apply_global_domain_term_mappings,
    collect_global_term_disputes,
    collect_stable_moss_term_candidates,
    discover_global_domain_term_mappings,
    select_relevant_game_lexicon_terms,
    repair_with_user_glossary_terms,
    verify_term_source_urls,
)


from twobyteasr.subtitle_rules.correction_safety import (
    apply_reference_consensus_corrections,
    apply_correction_edits,
    asr_consensus_similarity,
    broad_consensus_support_count,
    build_asr_difference_hints,
    build_gacha_quantity_hints,
    build_gacha_term_hints,
    build_strong_reference_consensus_hint,
    consensus_candidate_is_safe,
    correction_is_safe,
    decompose_broad_edit,
    find_unique_patch_span,
    hinted_domain_term_change_is_supported,
    hinted_quantity_change_is_supported,
    nearby_glossary_candidates,
    normalize_asr_supports,
    reference_differences_are_compatible,
    reference_consensus_edits,
)


from twobyteasr.subtitle_rules.polishing import (
    apply_final_segment_boundary_dedup,
    boundary_overlap_length,
    call_correction_api,
    filter_untrusted_polished_text,
    polish_subtitles,
    repair_introduced_boundary_duplicates,
    trim_content_prefix,
    trim_content_suffix,
)
