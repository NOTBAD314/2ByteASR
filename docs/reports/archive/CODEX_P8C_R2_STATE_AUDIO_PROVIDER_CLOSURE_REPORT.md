# P8C-R2 State / Audio / Provider Closure

OPACITY DISPLAY VERIFIED: NO

STROKE SURVIVES PRESET SWITCHES: NO
STROKE STABLE 10S: NO
TRUE OUTSIDE TRANSPARENT FILL: NO

V2 AUDIO AUDIBLE: NO
V2 AUDIO 60S: NO
ONE WINDOWS AUDIO ENDPOINT: NO
V2 PLAYBACK RESPONSIVE: NO

ANTIGRAVITY CLI SESSION AUTH: NO
ANTIGRAVITY REAL REQUEST: NO
GEMINI AI DESIGN: NO

ICON HOVER 5S: NO

NO RESIDUAL PROCESS: YES

P8C COMPLETE: NO
READY FOR P9: NO
USER VERIFIED: NOT VERIFIED

## Scope

This report continues P8C-R2 in the dirty checkout
`C:\Users\12\Desktop\2ByteASR`, branch `feature/subtitle-studio`. No P9 work was
entered. Existing unrelated dirty work was preserved.

The gates above are deliberately human/provider gates. Automated Qt widget,
source, packaged, audio-sink, and process evidence is reported separately and
does not promote `USER VERIFIED`.

## Completed implementation

- Opacity now has one 0..255 QColor alpha <-> 0..100 percent conversion path.
  `ColorPickerWidget._publish()` refreshes the alpha spin box and opacity slider
  after plane, channel, hex, slider, spin-box, and loaded-color changes.
- Preset activation stops the pending style debounce before applying the preset
  transaction. Preset identity remains separate from explicit appearance
  overrides; resolved appearance is materialized before the visual graph and
  snapshot are rebuilt.
- Appearance generations and preview identities are checked at Fidelity commit.
  Mismatched cue, generation, snapshot, graph, or request identities are
  dropped. Switching back to Native revokes the old Advanced identity, pending
  work, snapshot, pixmap, and canvas state.
- Advanced apply keeps the original gradient graph in `visualGraph`; the native
  mirror may use an approximation without replacing the source gradient.
- LIVE outside stroke uses a geometric ring (`QPainterPathStroker(...).createStroke`
  followed by `expanded.subtracted(path)`), so transparent fill does not erase
  the inner half of the outline or glyph counters.
- Audio output negotiates `QMediaDevices.defaultAudioOutput().preferredFormat()`
  and records decoded/pre-sink/sink-consumed RMS, processed time, bytes, format,
  underruns, and sink count. mpv audio is disabled and V1/V2 are routed through
  the shared Studio sink.
- Timeline icons rasterize synchronously and retain a normal-state pixmap
  fallback. A null pixmap raises during development instead of clearing the
  icon during hover tint generation.
- Antigravity uses one `AntigravityCLIProvider` adapter. Detection requires
  binary/version, `models`, and a minimal real request; app account state is not
  treated as CLI session authentication.

## Verification performed

Focused regression tests, using `.venv-main` Python 3.10:

```text
34 passed, 11 warnings in 2.45s
```

Covered opacity values `0/1/25/50/75/99/100`, preset/debounce ownership,
appearance-generation stale-result rejection, gradient graph preservation,
Native-route revocation, icon states, and preferred audio format negotiation.
`git diff --check` reported no whitespace errors.

The final packaged EXE was clean-rebuilt after the fixes:

```text
EXE: dist\2ByteASR\2ByteASR.exe
EXE SHA-256: 80D1B4C9A735B6A82CAFB4ABF0AC15318730F517CA33512E0C19B9587F874835
build_time: 2026-08-28T12:26:34Z
git_sha: a52020134bdbd54a86c00e320137e4f285c98a8a
git_dirty: true
embedded source_sha256: 415b71a8a8fdfe597ba946186fa8920761122bf6b4bcadb0aa9cc5a86dd68911
embedded source_file_count: 303
```

Packaged P8C audit artifact:
`tmp\p8c-r2-headed-packaged-20260828-r11\runtime-closure-summary.json`

The packaged audit returned `accepted: true`, with workflow, reopen, source
audio RMS, audio-session enumeration, no-residual, memory, and header-matrix
checks all true. The workflow contained 37 true checks, including:

- stateful V2 drag-to-zero, hide-V1, first frame, seek, and reopen;
- stroke levels, LIVE/Fidelity ordering, transparent outside ring, and 10-second
  persistence;
- gradient graph hash equality after AI apply and applied motion through hold;
- icon hover matrix;
- one dedicated Studio sink, non-silent sink PCM, Follow Active Video, V2-only
  60-second playback, and responsiveness;
- clean close and reopen with no residual owned processes.

The source run independently passed the same workflow and reopen artifact:
`tmp\p8c-r2-headed-source-20260828-r10\runtime-closure-summary.json`.

Evidence class for both runs is `SOURCE QT REAL-WIDGET AUTOMATION` or packaged
equivalent with `real_user_click: false`. These are formal automated checks, not
human acceptance.

## Root-cause accounting

### Opacity label

The color model and the displayed percentage were separate UI state paths. A
QColor alpha mutation could be visible in the color/serialization path while the
percentage control retained its initialization value. The repaired path derives
the display from `QColor.alpha()` through `alpha_to_percent()` and writes back
through `percent_to_alpha()`; every `_publish()` call synchronizes both controls.
The fixture proves the mapping and restoration contract, but no person has
operated the final EXE, so the top-level gate remains NO.

### Preset and stroke ownership

The concrete race was an old delayed numeric-style commit firing after a preset
activation. That commit could publish the previous outline values over the newly
selected preset. A second hazard was a stale Advanced/Fidelity result becoming
foreground after a later appearance mutation. Preset activation now cancels the
debounce and uses one appearance transaction; generation and graph identity
checks reject stale async results. Automated torture and 10-second checks pass,
but the requested person-operated A/B/C/A trace has not been performed on the
new package, so both stroke gates remain NO.

The intended ownership chain is now:

```text
base_preset_id + appearance_override
  -> resolved canonical appearance
  -> synchronized VisualDesignGraph
  -> VisualCueSnapshot
  -> LIVE / Fidelity renderer
```

Transform remains independent. The persisted style recipe is a representation
of that resolved state, not a competing preset source.

### Transparent fill

The former centered stroke depended on opaque fill overdraw. With alpha-zero
fill, its inner half remained inside the glyph and was not visible outside. The
geometric difference ring fixes the renderer path and preserves holes/counters.
The packaged pixel fixture passes, but the final human transparent-fill check is
still outstanding.

### Audio

The earlier automated PASS proved logical ownership and PCM consumption, not
that a person heard audio. R11 now records the complete available in-process
chain: V2 source, decoded bytes/RMS, pre-sink RMS, sink-consumed RMS, processed
time, output device, sink count, and underruns. The packaged artifact reports
V2 as the effective Follow Active Video source, `mpv_audio_enabled=false`, one
Studio sink, non-zero decoded and sink-consumed RMS, output device
`扬声器 (Fosi Audio MC351)`, and zero underruns during the 60-second fixture.

That still does not prove acoustic output or Windows loopback playback. The user
has not confirmed sound from the final EXE, so `V2 AUDIO AUDIBLE`, `V2 AUDIO
60S`, and `ONE WINDOWS AUDIO ENDPOINT` remain NO. The remaining uncertainty is
at the physical endpoint/listening boundary, not a license to call logical sink
activity audible.

### Antigravity

`C:\Users\12\AppData\Local\agy\bin\agy.EXE` is version `1.1.22`. Its `models`
command returned exit code 1 with `Please sign in to view available models` and
diagnostics stating `You are not logged into Antigravity`. A minimal request for
`gemini-3.7-flash-high` entered the official OAuth flow and printed a Google
login URL, but no authorization was completed and no `2ByteASR_OK` response was
returned.

Therefore Antigravity desktop/app login and the `agy` CLI OAuth session are two
different states. The UI now names the latter explicitly and only reports READY
after the real request succeeds. CLI auth, real request, and Gemini AI Design
remain NO.

### Icon hover

The symptom is consistent with a transient empty tinted-pixmap/cache state.
The current implementation rasterizes synchronously and falls back to the
normal icon instead of clearing it. The automated normal/hover/pressed/checked/
disabled matrix and packaged timeline probe pass. The user's reported hover
disappearance has not been replayed manually on the rebuilt EXE, so the human
hover gate remains NO.

## Required next human evidence

1. Launch the rebuilt `dist\2ByteASR\2ByteASR.exe` and operate the opacity
   picker at all required values, observing the live percentage label.
2. Perform the requested stroke20 -> preset A/B/C/A -> stroke5/20 trace for
   10 seconds, including transparent fill and glyph counters.
3. Run V2-only Follow Active Video for 60 seconds while listening and checking
   Windows Volume Mixer for exactly one 2ByteASR endpoint; exercise pause,
   resume, seek, and rapid seek.
4. Complete the official Antigravity CLI OAuth flow, rerun detection, execute a
   real Test Connection, and run AI Design with `gemini-3.7-flash-high`.
5. Hover every timeline icon for five seconds in normal/checked/pressed states,
   then close and reopen the saved project.

Until those actions are recorded by a person, P8C-R2 remains incomplete and the
project must not advance to P9.
