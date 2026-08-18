"""Validated 2Byte Effect DSL and deterministic ASS override compilation."""

from __future__ import annotations

from typing import Any, Mapping


EFFECT_TYPES = {"none", "fade", "pop", "slide", "scale"}


class EffectValidationError(ValueError):
    pass


def _bounded_int(value: Any, name: str, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise EffectValidationError(f"{name} must be an integer") from exc
    if not minimum <= number <= maximum:
        raise EffectValidationError(f"{name} must be between {minimum} and {maximum}")
    return number


def validate_effect_part(value: Mapping[str, Any] | None) -> dict[str, Any]:
    payload = dict(value or {})
    effect_type = str(payload.get("type") or "none").strip().lower()
    if effect_type not in EFFECT_TYPES:
        raise EffectValidationError(f"unsupported effect type: {effect_type}")
    result: dict[str, Any] = {"type": effect_type}
    if effect_type == "none":
        return result
    result["duration"] = _bounded_int(payload.get("duration", 180), "duration", 1, 2000)
    if effect_type in {"pop", "scale"}:
        result["scale_from"] = _bounded_int(
            payload.get("scale_from", 85 if effect_type == "pop" else 92),
            "scale_from",
            10,
            400,
        )
        result["scale_to"] = _bounded_int(payload.get("scale_to", 100), "scale_to", 10, 400)
    if effect_type == "slide":
        result["offset_x"] = _bounded_int(payload.get("offset_x", 0), "offset_x", -1000, 1000)
        result["offset_y"] = _bounded_int(payload.get("offset_y", 80), "offset_y", -1000, 1000)
    return result


def validate_effect(value: Mapping[str, Any] | None) -> dict[str, Any]:
    payload = dict(value or {})
    if "entry" in payload or "exit" in payload:
        unknown = set(payload) - {"entry", "exit"}
        if unknown:
            raise EffectValidationError(f"unknown effect fields: {sorted(unknown)}")
        return {
            "entry": validate_effect_part(payload.get("entry")),
            "exit": validate_effect_part(payload.get("exit")),
        }
    allowed = {"type", "duration", "scale_from", "scale_to", "offset_x", "offset_y"}
    unknown = set(payload) - allowed
    if unknown:
        raise EffectValidationError(f"unknown effect fields: {sorted(unknown)}")
    return {"entry": validate_effect_part(payload), "exit": {"type": "none"}}


def builtin_effects() -> dict[str, dict[str, Any]]:
    return {
        "none": validate_effect({"type": "none"}),
        "fade": validate_effect(
            {"entry": {"type": "fade", "duration": 180}, "exit": {"type": "fade", "duration": 150}}
        ),
        "pop": validate_effect({"type": "pop", "duration": 180, "scale_from": 85, "scale_to": 100}),
        "slide": validate_effect({"type": "slide", "duration": 200, "offset_y": 70}),
        "scale": validate_effect({"type": "scale", "duration": 180, "scale_from": 92, "scale_to": 100}),
    }


def compile_effect_override(
    effect: Mapping[str, Any] | None,
    *,
    cue_duration_ms: int,
    play_res_x: int,
    play_res_y: int,
) -> str:
    normalized = validate_effect(effect)
    entry = normalized["entry"]
    exit_effect = normalized["exit"]
    cue_duration = max(1, int(cue_duration_ms))
    tags: list[str] = []
    fade_in = entry.get("duration", 0) if entry["type"] == "fade" else 0
    fade_out = exit_effect.get("duration", 0) if exit_effect["type"] == "fade" else 0
    if fade_in or fade_out:
        tags.append(f"\\fad({min(cue_duration, fade_in)},{min(cue_duration, fade_out)})")
    if entry["type"] in {"pop", "scale"}:
        duration = min(cue_duration, entry["duration"])
        tags.extend(
            (
                f"\\fscx{entry['scale_from']}",
                f"\\fscy{entry['scale_from']}",
                f"\\t(0,{duration},\\fscx{entry['scale_to']}\\fscy{entry['scale_to']})",
            )
        )
    elif entry["type"] == "slide":
        duration = min(cue_duration, entry["duration"])
        target_x = max(0, int(play_res_x) // 2)
        target_y = max(0, int(play_res_y) - 90)
        tags.append(
            f"\\move({target_x + entry['offset_x']},{target_y + entry['offset_y']},"
            f"{target_x},{target_y},0,{duration})"
        )
    if exit_effect["type"] in {"pop", "scale"}:
        duration = min(cue_duration, exit_effect["duration"])
        start = max(0, cue_duration - duration)
        tags.append(
            f"\\t({start},{cue_duration},\\fscx{exit_effect['scale_to']}"
            f"\\fscy{exit_effect['scale_to']})"
        )
    return "".join(tags)
