# P9A-R7.2 ASR Schema Contract Report

Scope was limited to the real ASR result-schema boundary (Stage 5), the FireRed 19→contradictory-telemetry bug, the packaged frozen-path Qwen result loss, cache contract versioning, focused tests, the exact user MP3 run, and production rebuild/startup verification. Studio UI, playback, FLV, waveform, AI design, motion, provider settings, packaging architecture, and P9B were not changed. A continuation pass (2026-08-31 evening) completed the remaining handoff items: build-id alignment, Qwen frozen-path fix, rebuild, startup matrix, and the packaged end-to-end acceptance run.

STAGE-5 ROOT CAUSE:

The FireRed adapter returned a canonical wrapper (`ASRResult` dict), while the audited model-stage wrapper counted it as 0 segments (`MODEL_FAILED empty_result`) and, because the FireRed stage is `allow_failure`, replaced the 1623-segment adapter result with `[]`. Stage 5 then received an empty token list and the old consumer code called `.get` on a list. The repaired contract counts the canonical wrapper (`result_type == "ASRResult"` → `len(segments)`), records a `MODEL_RESULT_SCHEMA` audit event before the verdict, and flattens exactly once at the Stage-5 boundary.

EXACT FAILING VARIABLE:
`firered_result` as handed to the Stage-5 boundary (old run); the failing downstream value was the list-shaped token payload inside the old mixed schema.

TYPE:
Old runtime boundary: `list` reached code expecting a mapping. New Stage-5 boundary: flat `list[dict]` (`Sequence[ASRSegment]`) produced by `_flatten_firered_stage5_result`.

SHAPE:
Old failure: list-shaped value at the `.get` expression. New contract: `{"result_type":"ASRResult","segments":[ASRSegment,...]}` at adapters, then a flat `list[ASRSegment]` for Stage 5. Invalid shapes raise `SchemaContractError` with producer, consumer, received type, expected schema, and bounded sample shape.

PRODUCER:
MOSS chunk merger and FireRed adapter/worker (`firered_aed_worker.py` → `normalize_firered_worker_result`).

CONSUMER:
`build_moss_host_primary_segments` through the explicit Stage-5 input boundary.

OLD SCHEMA:
Mixed raw list, wrapped dict, and nested list forms; FireRed worker `{"results": [...]}` could be observed as one outer model result; the audit wrapper counted the canonical wrapper as 0.

NEW/CANONICAL SCHEMA:
`ASR_RESULT_SCHEMA_VERSION = 2`; canonical `ASRResult` dict with flat `segments` containing validated `start`, `end`, and non-empty `text`. FireRed token timing is flattened once for Stage 5 (`FIRERED_STAGE5_SCHEMA` proves `canonical=19 → flat=1705` tokens in the packaged run). MOSS is normalized once after chunk merge.

MOSS RAW CHUNKS:
5 (parallel workers=2). Real source and packaged runs emitted bounded `MOSS_RAW_SCHEMA` events for all chunks.

MOSS FINAL SEGMENTS:
160 flat segments (real runs, both source and packaged). `MODEL_COMPLETED moss segment_count=160`.

MOSS NESTED LISTS:
0 in real runs. Nested-list fixtures are explicitly rejected by focused tests.

FIRERED WORKER SEGMENTS:
19 in the packaged acceptance run (`FIRERED_PROCESS`: raw=19, parsed=19; the in-process source run previously showed 1623 token rows). The 19 rows are chunk-level segments whose nested tokens flatten to 1705 timed tokens.

FIRERED ADAPTER SEGMENTS:
19 canonical segments (`FIRERED_NORMALIZED_SCHEMA`), flattened to 1705 tokens for Stage 5 (`FIRERED_STAGE5_SCHEMA`: `canonical_segment_count=19`, `flat_segment_count=1705`).

FIRERED TELEMETRY SEGMENTS:
`MODEL_RESULT_SCHEMA firered` shape = canonical ASRResult with `segments_len=19`; `MODEL_COMPLETED firered segment_count=19`. Worker 19 = adapter 19 = telemetry 19. The original 19→1 contradiction is closed by real-run proof.

FIRERED FORCED_ALIGN DTYPE ROOT CAUSE:
`log_probs` could reach `torchaudio.functional.forced_align` in an unsupported dtype (e.g. bfloat16). The worker now wraps `forced_align`, records `log_probs/targets` dtype+device (`align_dtype` telemetry), and casts only `log_probs` to float when it is outside float16/32/64.

FIRERED STDERR CLEAN:
Yes in the packaged acceptance run — worker stderr contains only the FireRed INFO config banner; no forced_align RuntimeError (checked programmatically).

QWEN REAL EXECUTED:
Yes. Packaged acceptance run: `MODEL_SELECTED/ENVIRONMENT_READY/STARTED/COMPLETED qwen3-asr`, `MODEL_COMPLETED segment_count=28`, `QWEN_INPUT_CHUNK_COUNT=28`, `QWEN_PARSED_RESULT_COUNT=28`, real local inference on `.venv-main` (checkpoint shards loaded on the RTX 5070 Ti), stderr contains only benign `pad_token_id` warnings.
Root cause fixed this round: the frozen path returns `_transcribe_qwen_worker(...)` successfully, but the function's `finally` block unconditionally ran `import torch` for GPU cleanup; the frozen GUI has no torch, so the `ModuleNotFoundError` raised inside `finally` discarded the worker's successful result and forced `SINGLE_SOURCE_DEGRADED`. The cleanup is now gated on `not sys.frozen` (mirroring the routing condition); the worker subprocess owns and releases its GPU memory. Regression test `test_frozen_qwen_worker_result_survives_finally_without_torch` fails on the old code.

REAL USER MP3 COMPLETE:
YES. Exact `C:\Users\12\Desktop\8月30日.MP3` (670.6 s) through the exact production EXE in the real user environment (no sandbox redirects): all 11 stages completed, task report `status=success`, elapsed ≈275 s. Counts: MOSS segments 160, FireRed segments 19 (1705 tokens), Qwen segments 28, final cues 199. Outputs: `C:\Users\12\Desktop\8月30日_剪映文稿.srt`, `..._剪映文稿.txt`, and project `C:\Users\12\AppData\Local\2ByteASR\Projects\8月30日\8月30日.2byteproj`. Persisted evidence: `dist\2ByteASR\reports\8月30日_字幕任务报告.json` and run log `C:\Users\12\AppData\Local\2ByteASR\logs\auto_asr_20260831_212506_38008_e54f8e.jsonl`.

MULTI_SOURCE_AGREEMENT:
108 cues (packaged acceptance run, `review_classification`).

MULTI_SOURCE_CONFLICT:
27 cues.

SINGLE_SOURCE_DEGRADED:
0 cues. The task no longer ends as single-source MOSS; `real_three_source_cues` persisted 5 bounded MOSS+FireRed+Qwen join rows.

PACKAGED VERIFIED:
YES. Build identifier unified at `2026.08.10-v7.18-asr-result-schema-v2` across `auto_asr.py`, `quick_start.py`, `subtitle_core.py`, `moss_firered_pipeline.py`; build metadata regenerated (`source_sha256=2a3fba2e...`, build_time 2026-08-31T13:22:12Z); EXE rebuilt at `C:\Users\12\Desktop\2ByteASR\dist\2ByteASR\2ByteASR.exe`. Startup matrix rerun after the ASR fix: 8/8 launches reached INTERACTIVE (`all_home_ui_reached=true`, no numpy/environment/probe failures); evidence preserved at `tmp\r7_2_startup\startup-matrix.json`. The packaged run log confirms `pipeline_build=v7.18` passed the in-EXE startup contract. Startup-fix regressions (addsitedir/parent sys.path/cwd mutations) were not reintroduced. Cache behavior: `audio`/`firered_vad` cache hits with matching signatures; stale `moss` cache rejected (`model_hash_or_settings_mismatch,upstream_hash_mismatch` → real re-run), and FireRed requires real execution each run (`real_execution_required`); no legacy-schema cache re-entered Stage 5.

TESTS:
`tests/test_p9a_r7_2_asr_schema_contract.py`: 8 passed (5 chunk-merge/flatten/contract cases, dtype telemetry parser, canonical count, and the new frozen-Qwen finally guard). Adjacent suites `test_p9a_r6_media_asr_truth.py` + `test_service_layer.py` + `test_asr_session.py`: 40 passed total; the two R6 exact-sequence assertions were updated for the intentional `MODEL_RESULT_SCHEMA` audit event inserted between `MODEL_STARTED` and the verdict. Byte-compilation passed for all changed modules. (Broader R6 collection remains blocked by the environment's missing `qtawesome`, unchanged from before.)

USER VERIFIED: NOT VERIFIED
