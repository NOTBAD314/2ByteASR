"""A small calibrated model over the evidence numbers of confirmed words. Shadow mode: it orders, it never removes.

Three ways are compared on whole recordings that were held out (never on the
neighbours of training words): the share of invented words overall, the share
per pattern (same sound, same position) with a minimum count, and a logistic
regression with a cross-fitted Platt calibration. Gradient boosting joins when
scikit-learn can be imported; the packaged program has none, so the logistic
regression is written here with numpy. Below MIN_SAMPLES measured answers from
MIN_MEDIA recordings the answer is "not enough data" and nothing else happens.
"""
from __future__ import annotations

from importlib.util import find_spec
import math

from .listen_intent import ACOUSTIC, FEATURES, sound_key

FIT = "listen-logit-1"
MIN_SAMPLES, MIN_PER_CLASS, MIN_MEDIA = 40, 8, 2
PATTERN_MIN = 3                      # answers a pattern needs before its own share is used
CATEGORICAL = ("position", "timing_source", "primary_model")
_LOG_SCALE = frozenset(("heard", "near", "known", "second_heard"))       # shares between 0 and 1, mostly tiny
MARGIN = .005                        # held-out Brier score the regression must beat the plain share by


def rows_of(samples):
    """The measured answers among samples: features, label (1 = not said), recording, pattern."""
    rows = []
    for sample in samples:
        features = sample.get("features")
        if sample.get("intent") not in ACOUSTIC or not isinstance(features, dict):
            continue
        if not any(type(features.get(name)) in (int, float) for name in FEATURES):
            continue
        rows.append(dict(features=features, label=1 if sample["intent"] == "ASR_INSERTION" else 0,
                         media=sample.get("media") or "", weight=float(sample.get("weight", 1.) or 0.),
                         pattern=(sample.get("sound") or sound_key(sample.get("suspect")), features.get("position") or "other")))
    return rows


def enough(rows):
    media = {r["media"] for r in rows if r["media"]}
    invented = sum(r["label"] for r in rows)
    counts = dict(samples=len(rows), invented=invented, spoken=len(rows) - invented, media=len(media),
                  need_samples=MIN_SAMPLES, need_each=MIN_PER_CLASS, need_media=MIN_MEDIA)
    ok = len(rows) >= MIN_SAMPLES and min(invented, len(rows) - invented) >= MIN_PER_CLASS and len(media) >= MIN_MEDIA
    return ok, counts


def _value(features, name):
    value = features.get(name)
    if type(value) not in (int, float) or value != value:
        return None
    return math.log10(max(0., float(value)) + 1e-4) if name in _LOG_SCALE else float(value)


def design(rows):
    """What turns features into a row of numbers, learned from training rows only."""
    import numpy as np
    numeric = []
    for name in FEATURES:
        values = [v for v in (_value(r["features"], name) for r in rows) if v is not None]
        if len(values) < 2:
            continue
        median = float(np.median(values))
        spread = float(np.std(values)) or 1.
        numeric.append(dict(name=name, median=median, scale=max(spread, 1e-6), flag=len(values) < len(rows)))
    categories = []
    for name in CATEGORICAL:
        counts = {}
        for r in rows:
            key = r["features"].get(name)
            if key:
                counts[key] = counts.get(key, 0) + 1
        kept = sorted((k for k, n in counts.items() if n >= 5), key=lambda k: (-counts[k], k))[:6]
        if len(kept) > 1 or (kept and counts[kept[0]] < len(rows)):
            categories.append(dict(name=name, values=kept))
    return dict(numeric=numeric, categories=categories)


def matrix(plan, features_list):
    import numpy as np
    width = sum(1 + c["flag"] for c in plan["numeric"]) + sum(len(c["values"]) for c in plan["categories"])
    out = np.zeros((len(features_list), width + 1))
    out[:, 0] = 1.
    for i, features in enumerate(features_list):
        at = 1
        for column in plan["numeric"]:
            value = _value(features, column["name"])
            out[i, at] = 0. if value is None else (value - column["median"]) / column["scale"]
            at += 1
            if column["flag"]:
                out[i, at] = 1. if value is None else 0.
                at += 1
        for column in plan["categories"]:
            key = features.get(column["name"])
            if key in column["values"]:
                out[i, at + column["values"].index(key)] = 1.
            at += len(column["values"])
    return out


def _sigmoid(z):
    import numpy as np
    return 1. / (1. + np.exp(-np.clip(z, -30., 30.)))


def _newton(x, y, weight, penalty, steps=60):
    """Weighted logistic regression with an L2 penalty on everything but the first column."""
    import numpy as np
    beta = np.zeros(x.shape[1])
    ridge = np.eye(x.shape[1]) * penalty
    ridge[0, 0] = 1e-9
    for _ in range(steps):
        p = _sigmoid(x @ beta)
        gradient = x.T @ (weight * (p - y)) + ridge @ beta
        hessian = (x * (weight * p * (1. - p))[:, None]).T @ x + ridge
        try:
            step = np.linalg.solve(hessian, gradient)
        except np.linalg.LinAlgError:
            step = np.linalg.lstsq(hessian, gradient, rcond=None)[0]
        beta -= step
        if float(np.max(np.abs(step))) < 1e-7:
            break
    return beta


def _platt(score, y):
    """(a, b) of p = sigmoid(a·score + b), with Platt's softened targets so few answers cannot give 0 or 1."""
    import numpy as np
    positive, negative = float(y.sum()), float(len(y) - y.sum())
    target = np.where(y > 0, (positive + 1.) / (positive + 2.), 1. / (negative + 2.))
    x = np.column_stack((np.ones(len(score)), score))
    beta = np.zeros(2)
    for _ in range(60):
        p = _sigmoid(x @ beta)
        gradient = x.T @ (p - target) + np.array([0., 1e-3 * beta[1]])
        hessian = (x * (p * (1. - p))[:, None]).T @ x + np.diag([1e-9, 1e-3])
        step = np.linalg.solve(hessian, gradient)
        beta -= step
        if float(np.max(np.abs(step))) < 1e-8:
            break
    return float(beta[1]), float(beta[0])


def folds(groups, limit=5):
    """Held-out sets of whole recordings. Words without a known recording are never test words."""
    sizes = {}
    for index, group in enumerate(groups):
        if group:
            sizes.setdefault(group, []).append(index)
    order = sorted(sizes, key=lambda g: (-len(sizes[g]), g))
    buckets = [[] for _ in range(min(limit, len(order)))]
    for group in order:                              # largest first into the smallest bucket
        min(buckets, key=len).extend(sizes[group])
    everything = set(range(len(groups)))
    return [(sorted(everything - set(test)), sorted(test)) for test in buckets if test]


def score(probability, y):
    """Held-out quality of probabilities: Brier, log loss, AUC, and what a 0.9 line would do."""
    import numpy as np
    p, y = np.clip(np.asarray(probability, float), 1e-6, 1 - 1e-6), np.asarray(y, float)
    result = dict(n=int(len(y)), brier=round(float(np.mean((p - y) ** 2)), 4),
                  log_loss=round(float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))), 4),
                  accuracy=round(float(np.mean((p >= .5) == (y > 0))), 4))
    positive, negative = int(y.sum()), int(len(y) - y.sum())
    if positive and negative:
        order = np.argsort(p, kind="mergesort")
        ranks = np.empty(len(p))
        ranks[order] = np.arange(1, len(p) + 1)
        for value in np.unique(p):                   # ties share their mean rank
            same = p == value
            if same.sum() > 1:
                ranks[same] = ranks[same].mean()
        result["auc"] = round(float((ranks[y > 0].sum() - positive * (positive + 1) / 2) / (positive * negative)), 4)
    else:
        result["auc"] = None
    high = p >= .9
    result["flagged_at_90"] = int(high.sum())
    result["spoken_flagged_at_90"] = int((high & (y == 0)).sum())     # real words a 0.9 line would have called invented
    result["invented_found_at_90"] = int((high & (y > 0)).sum())
    return result


def _share(labels):
    return (sum(labels) + 1.) / (len(labels) + 2.)


def _pattern_table(rows):
    table = {}
    for r in rows:
        table.setdefault(r["pattern"], []).append(r["label"])
    return {key: _share(labels) for key, labels in table.items() if len(labels) >= PATTERN_MIN}


def _held_out(rows, penalty=1.):
    """Out-of-recording predictions of the three ways, in the order of ``rows``."""
    import numpy as np
    y = np.array([r["label"] for r in rows], float)
    weight = np.array([max(.05, r["weight"]) for r in rows])
    prior, pattern, raw = np.full(len(rows), np.nan), np.full(len(rows), np.nan), np.full(len(rows), np.nan)
    parts = folds([r["media"] for r in rows])
    for train, test in parts:
        base = _share([rows[i]["label"] for i in train])
        prior[test] = base
        table = _pattern_table([rows[i] for i in train])
        pattern[test] = [table.get(rows[i]["pattern"], base) for i in test]
        if len({rows[i]["label"] for i in train}) < 2:
            raw[test] = math.log(base / (1. - base))
            continue
        plan = design([rows[i] for i in train])
        beta = _newton(matrix(plan, [rows[i]["features"] for i in train]), y[train], weight[train], penalty)
        raw[test] = matrix(plan, [rows[i]["features"] for i in test]) @ beta
    tested = ~np.isnan(raw)
    calibrated = np.full(len(rows), np.nan)
    for _train, test in parts:                       # the calibration of a fold never saw that fold's answers
        others = tested.copy()
        others[test] = False
        if others.sum() >= 10 and 0 < y[others].sum() < others.sum():
            a, b = _platt(raw[others], y[others])
            calibrated[test] = _sigmoid(a * raw[test] + b)
        else:
            calibrated[test] = _sigmoid(raw[test])
    return dict(y=y, tested=tested, prior=prior, pattern=pattern, raw=raw, logistic=calibrated, folds=len(parts))


def boosting(rows):
    """Gradient boosting on the same held-out recordings, when scikit-learn exists in this program."""
    if find_spec("sklearn") is None or find_spec("scipy") is None:
        return dict(available=False, reason="scikit-learn is not part of this program")
    import numpy as np
    from sklearn.ensemble import GradientBoostingClassifier
    y = np.array([r["label"] for r in rows], float)
    out = np.full(len(rows), np.nan)
    for train, test in folds([r["media"] for r in rows]):
        if len({rows[i]["label"] for i in train}) < 2:
            out[test] = _share([rows[i]["label"] for i in train])
            continue
        plan = design([rows[i] for i in train])
        model = GradientBoostingClassifier(n_estimators=80, max_depth=2, learning_rate=.08, subsample=.8, random_state=0)
        model.fit(matrix(plan, [rows[i]["features"] for i in train])[:, 1:], y[train])
        out[test] = model.predict_proba(matrix(plan, [rows[i]["features"] for i in test])[:, 1:])[:, 1]
    tested = ~np.isnan(out)
    return dict(available=True, **score(out[tested], y[tested]))


def compare(samples, *, with_boosting=True):
    """An honest side-by-side on held-out recordings. Says so when there is too little to compare."""
    rows = rows_of(samples)
    ok, counts = enough(rows)
    if not ok:
        return dict(state="not_enough_data", **counts)
    held = _held_out(rows)
    y, tested = held["y"], held["tested"]
    report = dict(state="compared", folds=held["folds"], tested=int(tested.sum()), **counts,
                  prior=score(held["prior"][tested], y[tested]),
                  pattern=score(held["pattern"][tested], y[tested]),
                  logistic=score(held["logistic"][tested], y[tested]))
    if with_boosting:
        report["boosting"] = boosting(rows)
    return report


def fit(samples, *, version=0, synthetic=False):
    """The model to keep (JSON-safe), or the reason there is none."""
    import numpy as np
    rows = rows_of(samples)
    ok, counts = enough(rows)
    if not ok:
        return dict(fit=FIT, state="not_enough_data", version=version, synthetic=bool(synthetic), **counts)
    held = _held_out(rows)
    y, tested = held["y"], held["tested"]
    validation = dict(folds=held["folds"], tested=int(tested.sum()),
                      prior=score(held["prior"][tested], y[tested]),
                      pattern=score(held["pattern"][tested], y[tested]),
                      logistic=score(held["logistic"][tested], y[tested]))
    plan = design(rows)
    weight = np.array([max(.05, r["weight"]) for r in rows])
    beta = _newton(matrix(plan, [r["features"] for r in rows]), y, weight, 1.)
    a, b = _platt(held["raw"][tested], y[tested]) if tested.sum() >= 10 else (1., 0.)
    better = (validation["logistic"]["brier"] + MARGIN <= validation["prior"]["brier"]
              and (validation["logistic"]["auc"] or 0.) >= .6)
    return dict(fit=FIT, state="ready" if better else "not_better", version=version, synthetic=bool(synthetic),
                plan=plan, beta=[round(float(v), 6) for v in beta], calibration=[round(a, 6), round(b, 6)],
                validation=validation, **counts)


def predict(model, features):
    """The calibrated chance that the word was not said, or None when the model or the numbers are missing."""
    if not model or model.get("state") != "ready" or not isinstance(features, dict):
        return None
    if not any(type(features.get(name)) in (int, float) for name in FEATURES):
        return None
    import numpy as np
    z = float((matrix(model["plan"], [features]) @ np.array(model["beta"]))[0])
    a, b = model["calibration"]
    return round(float(_sigmoid(a * z + b)), 4)
