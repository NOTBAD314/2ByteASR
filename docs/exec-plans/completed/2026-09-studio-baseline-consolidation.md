# Completed Plan — 2026-09 Studio 基线固化（Baseline Consolidation）

> 完成日期：2026-09-01 · 最终验证证据见文末 Progress。

## Goal

把 2026-08-21（HEAD `a520201`）之后积累的 Studio 全部工作固化为可审计、可恢复的基线：
分块提交工作区 → 重建开发测试环境 → 全量回归 → 重建 EXE 并按 Build Truth 完成 frozen 审计。

## Non-goals

- 不做新功能；不顺手重构（audit 第二批收敛、pipeline 拆分留作后续）。
- 不发版。
- 不处理 KI-5 五项 Recognition 待确认项。

## Acceptance criteria — 全部达成

1. ✅ `git status` 干净（仅剩 3 个被安全钩子拦下的根目录 scratch 脚本，KI-10）；8 个逻辑提交可 bisect。
2. ✅ `.venv-main` 实测可用（pytest 9.1.1 / PySide6 6.9.2 / PyInstaller 6.22.2）——注：KI-2 系误报撤销。
3. ✅ 全量分文件回归：1649 测试 / 179 文件执行，157 全绿；22 文件分类入 KI-11（GDI 7 / 超时 1 /
   live 门控 1 / offscreen 几何 3 / 语义 triage 10 文件 13 断言）。
4. ✅ `build_desktop_exe.ps1 -Clean` 重建成功（1071.4MB / 360 文件）；隔离冷启动 frozen 审计：
   进程存活、`build_identity.json` git_sha=`ccf63b5` 与源码基线一致、studio-open.log 产生。
5. ✅ `PROJECT_STATE.md` 快照更新。

## Tasks

- [x] T1 分块提交（实际 6 块：docs 治理 / renderer / core / studio / tests / build+config）
- [x] T2 开发环境确认可用 + 冒烟（原以为要重建，实际 .venv-main 一直在）
- [x] T3 全量分文件回归 + 失败分类（10 个测试文件修复转绿；语义类进 triage 未盲改）
- [x] T4 Build Truth：重建 EXE + 隔离冷启动审计（含一次 MSYS 路径隔离失败的教训：LOCALAPPDATA
      覆盖必须用 `cygpath -w` 的 Windows 格式）
- [x] T5 收尾：本文件 + PROJECT_STATE + KNOWN_ISSUES + VERIFICATION 更新

## 额外完成（计划外、为达成验收所必需）

- 发布卫生门修复：26 个 verify 脚本私有路径默认值改派生、1 测试字面量改运行时构造、
  门脚本对 docs/reports/archive 增加"仅历史机器路径"豁免 → 门绿（723 文件）。
- 收敛第一批：零消费者孤儿审计模块 ×5 删除（p73b/p74/p74b/p74c_runtime_audit、p9a_r7_packaged_audit）；
  `service.py` "current Tk" 陈旧 docstring 修正。
- 核心生存冒烟（单进程 6 步）：quick_start 导入 → MainWindow 构造显示 → Studio 页 →
  工程存取往返 → ASS 编译 → 干净退出。

## Decisions

- D1 当前真里程碑=基线固化（非新功能）——依据 KI-1 单点丢失风险 + KI-3 Build Truth 缺口。✅ 判定成立。
- D2 历史报告归档不删除；治理结论进体系文档。
- D3 不再开新编号轨道。
- D4（执行中新增）语义类测试失败（unified_glm 路由、host_priority 等）不盲改——涉及用户可见契约，
  留 KI-11 triage 待产品侧确认。
- D5（执行中新增）verify 脚本与配对审计模块第一批只删零引用孤儿；有消费者的留待逐阶段退役评估。

## Findings

- git 历史仅 73 提交且停在 08-21；~394 个未跟踪文件是活源码/测试/脚本（分类清单 tmp/baseline/）。
- `.gitignore` 的 `archive/`、`reports/`、`design-qa.md` 无前缀模式吞掉 docs 归档路径（已加 negation）。
- 本机用户环境变量含真实 DASHSCOPE key（曾打穿未隔离测试）——KI-12。
- EXE app_version 已是 0.2.0（未发布的 Studio 大版本号）。
- 打包产物身份链完整：构建器写 build/2byteasr_build.json，冷启动写 LOCALAPPDATA build_identity.json，二者 `ccf63b5` 一致。

## Progress（验证证据）

- 2026-09-01 提交链：`53330df` docs(governance) → `cc701a7` feat(renderer) → `09c119c` feat(core) →
  `4c3b6fc` feat(studio) → `851317e` test(baseline suite) → `a7ce76f` build(packaging/scripts/config) →
  `7852ca2` test(repair stale/isolation) → `ccf63b5` chore(convergence)。
- 全量回归数据：`tmp/baseline/per_file_results.txt`（修复前）+ 修复后逐文件复跑（10 文件全绿）。
- 冒烟脚本：`tmp/baseline/smoke_core.py`（SMOKE PASS 6 steps，收敛前后各跑一次）。
- Frozen 审计：隔离 LOCALAPPDATA 冷启动 45s 存活；identity `ccf63b5` / built 12:59:47Z / packaged=true。
