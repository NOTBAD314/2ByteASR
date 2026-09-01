# P9A-R5 Root-Cause Report

Date: 2026-08-31  
Round: P9A-R5  
Scope: root-cause repair and bounded packaged/runtime evidence only.

This report does not enter P9B, redesign Studio, add a compatibility manager,
add a polling workaround, or change the ASR Runtime main flow. The worktree was
already dirty; unrelated changes and all `tmp\p9a-r5` evidence were preserved.

## Evidence boundary

- **Source:** current checkout and the named functions/classes.
- **Focused tests:** offline/unit coverage; these are not user acceptance.
- **Packaged/headed:** evidence from the frozen executable and the formal audit
  harness, with the embedded build identity recorded below.
- **Real provider:** a credentialed external Generate request. It was not run
  in this round.
- **Real-user click:** a person operating the packaged GUI. It was not done.

Automated `accepted=true` values below therefore mean that the stated audit
contract passed; they do not promote the result to human acceptance.

## Packaged provenance

Executable:
`C:\Users\12\Desktop\2ByteASR\dist\2ByteASR\2ByteASR.exe`

PACKAGED BUILD ID:
`P9A-R5 2026-08-31 02:14:31 UTC git a520201+`

PACKAGED SOURCE HASH:
`ce321171db4d6e90828de35dd23feec77bf74d10db1a0b6f5f800b2e4bb16c74`

The runtime identity records `packaged=true`, `sys_frozen=true`, executable
path equal to the path above, git commit
`a52020134bdbd54a86c00e320137e4f285c98a8a`, and `git_dirty=true`. The current
package identity is present in the config, FLV, and overlay evidence listed at
the end of this report.

## P0 - AI configuration save blocker

AI CONFIG NAMEERROR ROOT:

The historical packaged failure is a stale caller/import mismatch introduced
while provider state was being cleaned up. The save path called
`activate_ai_service`, while the packaged snapshot that produced the reported
`NameError` did not provide that symbol at the call site. The current source
has one concrete definition in `twobyteasr\llm_config.py` and explicit imports
in the callers that need it. No retained log contains the original exact
traceback, so this is a source/provenance root-cause conclusion, not a claim
that the old traceback was freshly reproduced.

STALE CALLER:

`_save_ai_configuration` -> `persist_ai_configuration` in
`twobyteasr\ui.py` was the stale packaged path. The call now resolves to the
canonical `llm_config.activate_ai_service`; there is no second legacy
compatibility function.

FINAL CONFIG OWNER:

`activate_ai_service` is the only provider-identity activation function.
`update_active_profile` persists explicit endpoint edits. The single save
ownership path is:

`_save_ai_configuration`  
`-> persist_ai_configuration`  
`-> activate_ai_service`  
`-> update_active_profile`  
`-> legacy.configure_runtime_llms`  
`-> GLOBAL_PROVIDER_REGISTRY.bind`

Credentials remain separately stored through the existing Windows DPAPI path.
Save does not issue a live API request; Connection Test remains an independent
operation.

SAVE/REOPEN VERIFIED:

Yes, as a formal packaged audit on the current build. Both phases report
`accepted=true`, `identity=true`, and `ai_config_persistence=true`:

- `tmp\p9a-r5\latest-config\save\runtime-result.json`
- `tmp\p9a-r5\latest-config\reopen\runtime-result.json`

The persisted `service`, `provider`, `transport`, `base_url`, `model`, and
recognition-start config gate all matched after save, close, reopen, and start.
Offline focused tests cover DeepSeek, Antigravity, and a generic
OpenAI-compatible endpoint without a network request.

## P1 - long FLV audio seek

FLV AUDIO SEEK COMMAND BEFORE:

The stale decoder path was post-input seeking:

`ffmpeg -i input -ss TARGET ...`

That form can decode from the beginning before applying the accurate seek. This
is the historical/source-audit path; it is not the command recorded by the
current packaged FLV run.

FLV AUDIO SEEK COMMAND AFTER:

The current command is input-side seek, followed by clock-aware startup PCM
trim at a PCM-frame boundary:

`ffmpeg.exe -hide_banner -loglevel error -nostdin -ss 3600.000000 -i <input.flv> -vn -sn -dn -af atempo=1.000000 -f s16le -ac 2 -ar 48000 pipe:1`

The decoder does not repeatedly restart while its first block is delayed. The
ring generation is reset for the new source, and `trim_startup_pcm` discards
only audio already behind the advanced project clock. No arbitrary FLV sleep
was added.

1H SEEK AUDIO LATENCY MP4:

`203.523 ms` seek-to-first-decoded/sink-consumed elapsed, with all recorded
target-seek checks true. This successful sample is from an earlier packaged
build,
`P9A-R5 2026-08-30 16:43:50 UTC`, source hash
`76fe2d8da548559ac3ec1e95282191472d317cf584989022c1341892793489f5`. It is
useful latency evidence, but it is not provenance proof for the current
`02:14:31` executable. A separate current-build MP4 success sample was not
captured.

1H SEEK AUDIO LATENCY FLV:

`1928.567 ms` seek-to-first-decoded/sink-consumed elapsed in the current
packaged build. This is `1.929 s`, inside the stated ideal `<2 s` target;
`hard_ceiling_4s=true` and `decoder_not_restarted_while_waiting=true`. The new
stream is generation `2` after the old generation `1`.

The current FLV telemetry shows `decoder_command_start_ms=3600000`,
`source_start_ms=3601526`, `startup_requested_source_ms=3601526`,
`startup_trim_ms=1526`, and `source_start_metadata_ms=3601525.979`. The hard
four-second gate passes; the result is just outside the stated ideal two-second
target.

Root cause of the historical no-audio result:

`drift_ms` is defined as `requested - estimated`. During a long FLV seek, a
negative drift means the decoder/sink is already ahead of the presentation
clock. The old logic treated that observation as a reason to restart at the
earlier requested position. Each restart invalidated the generation that had
begun producing PCM, so the target audio was repeatedly discarded. The repair
keeps negative drift from causing a restart, requires two consecutive positive
drift samples above the threshold, and still restarts immediately for a dead
process, source change, or sample-rate change.

### Media timestamp audit

Read-only `ffprobe` was run against the actual MP4 and FLV fixtures.

| Fixture | Format / stream | `start_time` | `time_base` | first packet PTS/DTS |
| --- | --- | ---: | --- | --- |
| MP4 | format | `0.000000` | - | - |
| MP4 | video 0 (`h264`) | `0.000000` | `1/60` | `0.000000 / -0.016667` |
| MP4 | primary audio 1 (`aac`) | `0.000000` | `1/48000` | `-0.021333 / -0.021333` |
| FLV | format | `0.021000` | - | - |
| FLV | video 0 (`h264`) | `0.998000` | `1/1000` | `0.998000 / 0.981000` |
| FLV | audio 1 (`aac`) | `0.021000` | `1/1000` | `0.021000 / 0.021000` |

The MP4 has an initial negative audio PTS and negative video DTS. The tested
FLV has no negative audio timestamp; its audio starts at `21 ms` and its video
starts at `998 ms`. The Studio media-pool record agrees: the FLV is actually
`h264/aac`, both time bases `1/1000`, not FLV1.

## P2 - advanced AI overlay ownership

OVERLAY REMOVER:

In the latest packaged headed run, the only actual overlay removal was:

`caller=AdvancedLiveCanvas.hideEvent`  
`reason=playhead`  
`cue_active=false`  
`scene_alive=true`  
`opacity=1.0`  
`overlay_id=0`  
`time=10:23:11.587`

It occurred after the cue ended. The run reported
`rejected_active_removals=[]`; no playing-time active cue removal was observed.

CALL STACK:

The active-removal rejection unit test captures a call stack and asserts the
test caller is present. The current headed remover record itself has no stack
field, so there is no honest caller stack to attribute to a premature removal.
The observed remover is therefore `AdvancedLiveCanvas.hideEvent`, with the
important condition `cue_active=false`, not a proven reproduction of the
user-reported playing disappearance.

PLAYING/PARUSED OWNERSHIP:

`VISUAL_GRAPH`/`AdvancedLiveCanvas` owns live overlay ID `0`; Transform uses ID
`1`. During the required `500/1000/2000/3000 ms` playing checkpoints, the same
scene ID and visual-graph hash remained published with nonzero alpha. Pause
kept the overlay (`position_ms=1567`), and resume kept it (`position_ms=1876`).

FIX:

Overlay lifecycle events now record time, cue, renderer path, caller, reason,
playing/paused state, scene ID, overlay ID, graph hash, and active/scene/opacity
conditions. `remove_compositor_overlay` rejects a removal while an active cue
has a live scene and positive opacity, records the stack for that rejection,
and permits removal when the cue is inactive. The repair does not add a timer
that republishes the overlay.

The formal packaged headed evidence is:
`tmp\p9a-r5\overlay-latest\runtime-result.json` and
`tmp\p9a-r5\overlay-latest\localappdata\2ByteASR\logs\studio-open.log`.
Its audit result is `accepted=true`, but the user's exact real-widget
playing disappearance remains unverified.

## P3 - playback startup state

STARTUP CLOCK READY TIME:

The latest headed packaged run records:

`MEDIA_OPENING (0.098 ms)`  
`-> CLOCK_SYNCING (419.236 ms)`  
`-> READY (419.277 ms)`  
`FIRST_FRAME_READY (484.418 ms)`  
`FIRST_AUDIO_READY (859.769 ms)`

Playback release is gated on the first valid media-clock synchronization. No
`sleep()` or fixed two-second delay was introduced, and no second continuous
playback clock was added. A separate long-FLV audit recorded
`CLOCK_SYNCING=386.424 ms`, `READY=536.996 ms`,
`FIRST_FRAME_READY=657.985 ms`, and `FIRST_AUDIO_READY=1039.567 ms`; those are
fixture-specific timings, not a replacement for the headed values above.

The short initial repeat reported by a human was not reproduced by this formal
run, so it is not marked as human-closed.

## P4 - GPU assist

GPU DECODE MP4:

`codec=H.264`, `requested=auto-safe`, `selected=d3d11va`,
`software_fallback=false`.

GPU DECODE FLV:

The tested FLV is `H.264/AAC`, not FLV1. Its final selection is
`requested=auto-safe`, `selected=d3d11va`, `software_fallback=false`.

The mpv launch includes `--hwdec=auto-safe --vo=gpu-next --gpu-api=d3d11`.
No claim is made that unsupported FLV1 is GPU-decoded, and FFmpeg audio seek,
ffprobe, provider calls, and Python orchestration remain on their existing CPU
paths.

## P5 - Antigravity Generate

ANTIGRAVITY GENERATE FAILURE STAGE:

`NOT CLASSIFIED`

ANTIGRAVITY REAL GENERATE:

`NOT RUN`

The available evidence reaches `SESSION READY`, `Antigravity CLI Session
READY`, and `2ByteASR_OK`. No login or authentication change was made. Because
no real Generate command was invoked, there is no truthful `PROCESS`,
`TIMEOUT`, `EMPTY_OUTPUT`, `JSON`, `SCHEMA`, or `QUALITY` classification, and
no generic provider failure is reported as a current result.

## P6 - HyperFrames/GSAP architecture proposal

HYPERFRAMES/GSAP ARCHITECTURE PROPOSAL:

1. **LLM Art Direction** emits a semantic effect intent, never executable
   project code.
2. A registry validator resolves the intent to a vetted HyperFrames/GSAP
   component ID plus a typed, bounded parameter object.
3. HyperFrames and GSAP own motion authoring and the live transparent overlay
   preview. The existing single overlay ownership model remains authoritative.
4. Remotion consumes the validated component specification for deterministic
   final rendering. Preview and export use the same normalized parameters.
5. Shotcraft can assist with shot/template selection and timing suggestions;
   it does not become a renderer or state owner.

The persisted project state should be limited to:

`component_id + validated_parameters + schema_version`

It must not persist arbitrary LLM-generated JavaScript. Suggested registry
families include manga impact, speed lines, RGB split, CRT scan, VHS, mosaic
reveal, pixelation, blur/displacement, text slicing, per-character animation,
halftone, ink wipe, neon scan, HUD, noise, and chromatic aberration. Each
component needs a declared input schema, deterministic seed policy, preview
fallback, and export implementation before it can be selected.

This is a proposal only. No P6 implementation was made in this round.

## Verification and closure status

Focused verification:

`.\.venv-main\Scripts\python.exe -m pytest -q tests/test_p9a_r5_root_cause.py tests/test_p9a_r3_stability_motion.py`

Result: `39 passed in 0.64s`.

Adjacent regression coverage (`test_p8c_r3_provider_profiles.py`,
`test_playback_clock.py`, `test_studio_mpv.py`, and `test_studio_ai.py`) also
passed: `42 passed in 0.42s`.

`py_compile` passed. `git diff --check` reported only the existing CRLF/LF
conversion warnings and no whitespace errors.

CLEAN CODE LIMIT:

The aggregate worktree diff is already much larger than 200 lines because it
contains earlier P6-P9 work and many unrelated dirty files. A reliable R5-only
net count cannot be derived from that aggregate diff. The R5 edits are limited
to the existing provider, audio, overlay, and startup paths plus focused tests;
they do not introduce a manager, fallback layer, polling loop, or duplicate
clock. This continuation added only this report.

PACKAGED VERIFIED:

Partial formal verification only: current-package identity, AI save/reopen,
current-package long-FLV audio seek, headed overlay lifecycle, startup-state
trace, and final GPU selection are recorded above. Current-package MP4 seek
provenance is incomplete, and Antigravity real Generate was deliberately not
run.

USER VERIFIED: NOT VERIFIED

## Evidence index

- Config save/reopen: `tmp\p9a-r5\latest-config\save\runtime-result.json`,
  `tmp\p9a-r5\latest-config\reopen\runtime-result.json`
- Current FLV seek: `tmp\p9a-r5\final-audio-flv-next2\runtime-result.json`
- Earlier MP4 seek sample: `tmp\p9a-r5\final-audio-mp4\runtime\runtime-result.json`
- Overlay headed run: `tmp\p9a-r5\overlay-latest\runtime-result.json`
- Overlay/startup log: `tmp\p9a-r5\overlay-latest\localappdata\2ByteASR\logs\studio-open.log`
- Current package identity: `tmp\p9a-r5\latest-config-local\2ByteASR\logs\build_identity.json`
- FLV package identity: `tmp\p9a-r5\final-audio-flv-next2\localappdata\2ByteASR\logs\build_identity.json`
- Focused tests: `tests\test_p9a_r5_root_cause.py`,
  `tests\test_p9a_r3_stability_motion.py`
