# Windows file workflow — 2026-09-15

## Goal
Listary global search, DOpus native Everything local/global search, and unified external media intake in the existing 2ByteASR GUI.
## Non-goals
No ASR, rendering, model, layout or third-party binary changes. No default file association takeover.
## Acceptance criteria
User matrix A–L; Unicode/multiple/invalid paths, IPC acknowledgement and crash recovery; configuration backups and rollback; source and frozen verification distinguished.
## Current state
DOpus 13.25; Everything 1.5.0.1423b, service running, IPC enabled; Listary 6.3.5.94. Root C# launcher delegates to dist/2ByteASR/2ByteASR.exe. quick_start.py passes argv only after heavyweight imports. Existing SingleInstanceGuard only handles ping. MainWindow file chooser and drop each update media_paths. Listary DOpus disabled, folder target OneCommander; existing DOpus 2ByteASR toolbar empty.
## Tasks
1. Extend existing IPC and early CLI; unify home intake and asynchronous validation.
2. Add focused protocol/intake/entry tests; preserve project-file entry and audit workers.
3. Build isolated complete package, validate real processes and GUI.
4. Back up and configure official DOpus/Listary integrations; validate search scope.
5. Integration documentation, ADR, state, selective commits and rollback.
## Findings
Existing unrelated dirty files recorded at entry; do not stage them. Official DOpus Find QUERYENGINE everything/everythingglobal exists. Everything requires no custom client.
## Decisions
Use existing media selection business state; external import appends without starting recognition. Windows ownership mutex remains authoritative, do not steal a live hung process endpoint. No new hotkeys.
## Blockers
None identified yet. Native tests may need approved execution outside filesystem sandbox.
## Progress
Read-only survey completed; implementation commencing.

- Source milestone: 23 focused/home regression tests passed. Normal entry A-E passed, F real second process delivered Unicode media to same PID in 0.422s. Initial harness early exit and stdout GBK printing failure retained; JSON evidence source-r3-results.json is complete. Screenshot needs next-frame capture before judging updated media rows. Existing Studio recognition attachment is cleared on new home intake to prevent unrelated imports being applied to an old Studio project.
