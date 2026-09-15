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
Listary 动作物理点击、DOpus 鼠标/拖入按钮受桌面接口限制：SetIsBorderRequired (0x80004002)，click geometry unavailable。保留 active，不将配置回读等同完整 UI 验收。
## Progress
Read-only survey completed; implementation commencing.

- Source milestone: 23 focused/home regression tests passed. Normal entry A-E passed, F real second process delivered Unicode media to same PID in 0.422s. Initial harness early exit and stdout GBK printing failure retained; JSON evidence source-r3-results.json is complete. Screenshot needs next-frame capture before judging updated media rows. Existing Studio recognition attachment is cleared on new home intake to prevent unrelated imports being applied to an old Studio project.

- 最终入口修正：旧 Studio 识别目标在新素材成功接收时清理，回归断言已补；23 项相关测试通过。
- 新包 r3：8cd1730，SourceSHA 10e750e46b296a0f9546a30972d04d66cb06664ffb6d727430b26f0eb37bb110，597输入/585原文件/309编译模块，Build Truth errors=[]。旧默认包及根启动器完整保存在 tmp/windows-file-workflow/default-backup；完整新包推广到 dist/2ByteASR。
- DOpus/Listary 用户配置修改前完整备份到本次 Codex outputs/backup-20260915。Everything/系统文件关联/现有热键未改。Local实际仅ProjectA+sub两条，Global含ProjectB第三条。
- 配置回滚真实往返：撤销新增动作/默认栏→根启动器正常主页→恢复当前集成，PASS。
- 文档、ADR、回滚脚本已编写；最终逐项验收结果追加于后文。源代码/包证明不能代替 Listary 实际动作点击。

## Final acceptance (2026-09-15)
A/B/C/D/E/F PASS on final formal root EXE, owner PID47688, F0.563s and foreground true. G/H PASS via actual DOpus selections and exact installed button DCF (same PID47968); physical toolbar clicks/drop remain unverified. I BLOCKED: Listary action persisted but desktop click geometry/capture unavailable. J/K PASS: native engine actual CSV local2/global3. L PASS: integration rollback and root homepage startup, then configuration restored. Relative launcher cwd and mixed video/audio/unsupported/missing PASS. Source Windows exclusive-lock and crash-recovery tests PASS. UNC real share and corrupt-codec ASR execution untested. Right-click shell optional integration omitted. Final package SHA256 a5ea8c7d9832cee44f2960399b079cbabbb54f4e5e6bba9ac8e4e7d7805e8d09. No broad ASR/rendering completion claim.
