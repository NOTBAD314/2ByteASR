# Timeline geometry ABI v1

Build with `cargo build --release --locked --offline` and run
`cargo test --release --locked --offline`. Keep the target directory outside
this checkout. The dynamic library exports cdecl symbols from `src/ffi.rs`.
The crate has no external dependencies.

Studio owns the project, locks, links, visibility, manual text, rich edit
commands, clips' rates, effects and media. Every handle is a disposable
geometry projection. Discard a stale handle and rebuild from a committed
revision. Keep one command writer per handle. Concurrent reads and freeing
during an active call are safe. A handle never borrows Python objects.

All values and array elements are signed 64-bit integers. Pointers must be
aligned and valid for the supplied counts for the duration of the call.
A zero count permits null. Each row contains a positive object ID, positive
track ID, start, exclusive end and source in. Use nonnegative ticks in one
timebase per handle (Studio uses ms). The left fragment retains its ID.
Track zero queries all lanes. Point hits use [t,t+1). Queries return the
total matching count in (start, ID) order and write at most capacity IDs.
Snap picks the earlier boundary on ties. Absolute frame or sample numbers
convert via tl_boundary with rational rate and nearest-even rounding.

Use tl_sync for external publications. Actual changes invalidate private
native history. Use tl_apply for one reversible batch of upserts and
removals. An unchanged result preserves the revision and redo branch.
Never mix commands from different projects. Native split and ripple assume
unit speed. Pass only eligible tracks and supply an old/new ID pair for
each clip spanning both sides. Leave rich transformations to Studio and
publish their resulting geometry. Native history alone cannot restore
a Studio document. tl_history reports undo depth, redo depth and reserved
delta bytes, excluding the index, allocator overhead and Python objects.

Errors are -1 for no snap, -2 for unknown handle, -3 for invalid arguments,
-4 for empty history and -5 for internal failure. Discard the handle on
internal failure. A missing tl_get row returns 0, a hit returns 1.

Each track has sorted blocks of at most 128 rows with a maximum end
and lazy offset. Queries skip disjoint blocks even for overlapping clips.
Ripple deltas contain only boundary/removed rows and affected track ranges.
Whole suffix blocks move in place. Worst-case overlap queries still visit
every row. `cargo run --release --example latency` prints native-only CSV
for synthetic tracks and increasing history depths of single-ID shifts.
It excludes ABI, synchronization, rendering and GUI latency.
