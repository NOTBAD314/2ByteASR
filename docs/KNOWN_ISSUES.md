# 已知问题与技术债（活清单）

> 维护规则：新发现的 bug/债务记到这里（或 active plan），解决后在条目上标 `[已解决 日期 证据]` 而不是直接删，
> 保留一个"最近已解决"小节即可。分级：🔴 风险级 / 🟡 应还债 / ⚪ 待确认。

## 🔴 风险级

### KI-1 整个 Studio 后期工作未提交（2026-09-01 仍存在）
- HEAD `a520201`（P22 RC 稳定化，约 2026-08-21）之后的所有工作只存在于工作区：
  79 个已跟踪文件修改（+20677/−10921）+ 约 300 个未跟踪文件（`studio_*` ~45 模块、视觉层、
  `renderer/` Remotion 源、~130 个测试、~100 个 verify 脚本）。
- 单点丢失风险 + 无法审计演进。**处置：见 active plan《2026-09 基线固化》分块提交。**
- 注意：未跟踪的 `studio*.py` 是**活运行源码**，任何 `git clean/reset/checkout` 都会毁掉它们
  （CODEX_REPO_TAKEOVER 立过的规矩）。

### KI-2 本机无可用开发测试环境（2026-09-01 实测）
- 系统 Python 3.10/3.12/3.14 均无 pytest+PySide6；`.venv-firered-llm` 指向已失效的 fake-python；
  `dist/2ByteASR` 是冻结布局无 python.exe。重建方法见 `VERIFICATION.md`。

### KI-3 P9B 之后多轮（P23.1 / P24 / P24B / P25.2.7+ / P25.3a–e）无报告、EXE 未重建
- 这几轮只有 scripts/verify_*、tests/test_p24*/p25_3*、tmp 日志与记忆留存；按 Build Truth 规则，
  源码层结论不适用于用户 EXE。下一轮动 Studio 前应先重建 EXE + 进程内审计确认现状。

## 🟡 应还债

### KI-4 Provider 真人验收门未全闭
- Antigravity 端点 150s 超时（P9A-R2 唯一失败项）；P9B 后 Provider 真人门开。

### KI-5 2026-08-13 DEEPSEEK/GROK 审查有 5 项未关闭且状态未知
- P0-01 CI wheels 部分安装触发全局 `--no-index`（需闭包哨兵/独立 staging）
- P1-02 API 部分成功被缓存；缓存签名缺 endpoint/model/协议（P2-9 修复不足）
- P1-04 超长 VAD region（>25s 块）不切分
- P1-05 无云 Key 时完全本地模式仍强制要求
- P1-09 settings.json 混入开发者配置模板
- Studio 阶段（08-22 起）淹没了 Recognition 侧跟进；不可假定已修，也不算现行阻断。需一轮确认。

### KI-6 Qt 测试单进程顺序执行会 GDI 崩溃
- 大量 Qt 测试同进程跑会 GDI 句柄耗尽 → pytest 127 闪退 / `test_studio_ui` 0xC0000409；
  单文件运行通过。**跑套件必须分文件**（见 VERIFICATION.md）。长期解法（GDI 归因/隔离）未做。

### KI-7 15 个阶段审计模块驻留包内
- `p64/p73b/p74*/p8a*/p8b/p8c/p9a_r*` 的 `*_runtime_audit.py / *_packaged_audit.py` 为历次打包验收内嵌，
  无统一 owner。应收敛为单一审计框架或移 scripts。

### KI-8 性能已知底线（未关闭项）
- Remotion 冷启 ~2.2s/帧（预览靠 220ms debounce + prefetch + LIVE 兜底，架构性接受）
- 打包冷启动存在 8.3s 事件循环空隙；`mpv_loadfile` 同步 253ms 在启动路径
- 10k cue Ctrl+A settled 门在共享进程偶发 621ms；30min soak RSS 高水位未平台化（P22.9 风险）
- P7.2 shell 目标（<300ms/<800ms）未达标声明；P7.1C 50ms 稠密渲染门未达

### KI-9 安全项：`torch.load(weights_only=False)`
- 2026-08-13 Mimosa 扫描中唯一真实告警（P2-21），其余 169 条为误报。未修。

### KI-10 文档/结构债
- `subtitle_core.py` 兼容门面 + `moss_firered_pipeline.py`（~17 万字符）单文件（契约见
  `docs/reports/archive/REFACTOR_COMPATIBILITY_MANIFEST.md`）
- `service.py` docstring 仍写 "current Tk"（主 UI 已是 PySide6）——顺手改，无风险
- CHANGELOG `Unreleased` 段需按下次发布整理
- 根目录历史构建快照 `dist-r7/ dist-r7b/ build/`、`screenshots/`、`.phase-4b-test-state/`、
  `.venv-firered-llm/`：已加入 .gitignore，物理保留供对照；确认无用后可人工删
- 根目录残留 3 个 scratch 脚本 `tmp_scan.py / tmp_report_scan.py / tmp_find_bad_escape.py`
  （2026-09-01 治理轮欲移入 `tmp/legacy-scratch/`，被代码安全钩子拦截 `.py` 移动）——
  确认无用后人工删除或移动即可

## ⚪ 待确认（下一步治理候选）

- `tests/data/`（未跟踪）里是什么 fixture，是否应入库。
- `assets/` 若干未跟踪截图与 ui-concepts 是否该入库或忽略。
- P22 性能守卫基线（冷启 1131ms 等）是否仍有人跑；若无，标注为历史基线。

## 最近已解决

- [2026-09-01] 文档治理：ARCHITECTURE.md 停留在 08-07（无 Studio）→ 已重写为总览 + docs/architecture 三篇。
- [2026-09-01] 根目录 65 份历史报告散落 → 已归档 `docs/reports/archive/` 并建 INDEX。
- [2026-09-01] .gitignore `archive/`、`reports/` 通配吞掉 docs 归档路径 → 已加 negation。
