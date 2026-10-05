"""Review checks for an already opened isolated real-project GUI audit.

The caller owns the normal startup, media readiness, screenshots and shutdown.
No ASR response is synthesized and this module starts no model or provider.
"""
from pathlib import Path


def review_ui_checks(page, output):
    """Generator: yield UI-settle delays; return real-widget receipts."""
    from .blank_project_audit import _capture
    from .studio_review import ReviewEvidenceAggregator
    from .studio_qc import review_candidates
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    project = page.project
    if project is None:
        raise RuntimeError('Open the real isolated project before review audit')
    aggregate = ReviewEvidenceAggregator()
    agreeable = []
    conflicting = []
    for cue in project.cues:
        item = aggregate.aggregate(project, cue)
        if item.source_coverage.get('minimum_count') == 3 and not item.requires_review and item.models_agree_text:
            agreeable.append(cue)
        if not item.models_agree_text and item.requires_review:
            conflicting.append(cue)
    if not agreeable or not conflicting:
        raise RuntimeError('Real evidence audit needs both a three-source agreement and a conflict')
    selected_before = page.selected_cue_id
    review_before = page._review_mode
    rows = []
    try:
        page._set_review_mode(True)
        yield .1
        for case, cue in [('agreement', agreeable[0]), ('conflict', conflicting[0])]:
            page.select_cue(cue.id)
            page._refresh_review_summary_strip()
            yield .2
            candidates = review_candidates(project, cue)
            headline = page.review_summary_text.text()
            item = aggregate.aggregate(project, cue)
            if case == 'agreement':
                passed = len(candidates) == 1 and {'MOSS', 'FireRed', 'Qwen'}.issubset(set(candidates[0].sources)) and '3 路独立来源' in headline
            else:
                passed = item.requires_review and not item.models_agree_text and '差异' in headline
            screenshot = output/f'review-{case}.png'
            _capture(page, screenshot)
            rows.append(dict(name='real review '+case, passed=passed, cue_id=cue.id,
                text=cue.text, headline=headline, sources=[list(c.sources) for c in candidates],
                coverage=item.source_coverage, screenshot=str(screenshot)))
            if not passed:
                raise AssertionError(rows[-1])
    finally:
        page._set_review_mode(review_before)
        if selected_before:
            page.select_cue(selected_before)
    return dict(passed=all(row['passed'] for row in rows), checks=rows,
        verification_layer='normal GUI on a real saved-project copy; no ASR inference')
