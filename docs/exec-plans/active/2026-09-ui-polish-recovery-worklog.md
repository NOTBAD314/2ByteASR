# 2026-09 UI Polish Recovery — 持续工作日志（recovery-worklog）

> **append-only 铁律**：本文件只允许在尾部追加新 session 区块，禁止重写/删除/重排历史。
> 每个 session（含额度中断前的最后一次）都必须留下区块——"做了什么/证据在哪/下一步"。
> 模板见文末。新执行者从这里最后一区块的「Recommended next step」续起。

---

## Session 1 — 2026-09-06 · 恢复审计与文档体系搭建

- **Session Time**: 2026-09-06（HEAD=e22b082，工作区 15 文件未提交）
- **Executor**: ZCode (GLM-5.3)，角色=恢复审计员+交接文档维护者（用户指定本阶段不做产品代码修改）
- **Goal**: 建立 4 份接力文档（master/worklog/bug-matrix/guidelines），完成字体/轨道/CTA
  三线现状诊断，产出 GPT-6 执行顺序。
- **Files inspected**（只读，零产品代码改动）:
  - 文档：`AGENTS.md`、`docs/PROJECT_STATE.md`（全）、
    `docs/exec-plans/active/2026-09-05-application-ui-ux-motion-polish.md`（polish 本体 plan）、
    `docs/KNOWN_ISSUES.md`（开放项）、`docs/exec-plans/active/` 目录清单。
  - 工作区 diff 全量过目（15 文件 +135/-82），逐文件分流（master §3 表）。
  - 源码：`twobyteasr/typography.py`（全）、`font_system.py`（全）、`design/tokens.py`（全）、
    `design/control_qss.py`（全）、`design/surface_qss.py`、`design/presentation.py`、
    `theme_manager.py:79-280`（_global_qss + apply_application_theme）、
    `main_ui_theme.py`（#primary/sectionTitle/roleCard 段）、`ui.py:5071-5104`（actionBar/CTA）、
    `ui.py:544-563/8747-8775`（字体注册/app 启动序）、
    `studio_video_flow.py:1155-1350/1447-1634`（代理/layers/compositor sync）、
    `video_compositor.py:195-338/371-480`（set_composition/paintEvent 帧龄判据）、
    `studio_media_pool.py:484-507`（active_video_clips z 序）。
  - 子代理穷举（Explore）：MainWindow 全类 3368-8442 行 setStyleSheet 路径 + #primary 三条
    规则级联 + 8beb621"窗口级优先"论据证伪。
- **Changes made**: 仅新增 4 份文档（本文件 + master + bug-matrix +
  `docs/design/2026-09-ui-polish-guidelines.md`）+ PROJECT_STATE 加本 plan 指针一行。
  **无任何产品代码改动**。
- **Verification done**: 代码级证据链（行号见 master §2/§8）；子代理穷举复核 M-1 机理；
  未做 headed 截图（本阶段范围外，且用户两张新截图未随会话提供=OPEN-Q2）。
- **Screenshots / evidence**: 无新截图。历史证据引用：polish plan M1 的
  `tmp/application-polish/before/` 15 张（2026-09-05，若 tmp 未清）；五十轮
  COMPOSITION_PAINT painted=1（EXE 进程内）。
- **Problems found**（详见 bug-matrix）:
  1. 【实证】CTA 塌权重=app 级三条 #primary 级联、control_qss 最后胜（13px/500）；
     8beb621 的"窗口级优先"说明与代码不符（窗口级 APP_QSS 副本只在 SpringDialog 上）。
  2. 【实证·方向】字重体系无治理：TYPE_SCALE 无字重维度；typography.py 明文弃 Heavy 与
     用户"思源 Heavy 主视觉"诉求冲突；CN/SC 族名混用+仅随包 Heavy 单字重 OTF，
     实际命中未钉死。
  3. 【待取证】V2 播放不显示=五十轮 EXE 修复真屏未证实，残余四候选（代理无帧/alpha 吃层/
     播放态重建退化/工程数据态），trace 三分支可定位。
  4. 【实证】按钮前景三源并存（icon on_accent 固定白 vs text_on_accent vs hub 硬编码）。
  5. 【实证】导出工作台一刀切 expanding+WrapLongRows（工作区未提交）违反字段宽度语义。
  6. 工作区 15 文件分流完成：✅9 / ⚠️4 / 🔶4（有重叠，见 master §3）。
- **Open issues**: OPEN-Q1（8beb621 0px 复验矛盾，机理已明、终裁靠 Session 0 截图）；
  OPEN-Q2（用户两张新截图未到）；OPEN-Q3（open_project trace 条件改动意图）；
  BM-03 全量（V2 trace 未取）。
- **Recommended next step**: GPT-6 从 **Session 0** 开始（master §10）：
  ①工作区 ✅ 项单独 commit；②headed 抓 5 张 before 截图 + 量 CTA 实际字号（终裁 OPEN-Q1）；
  ③然后 Chunk A（Typography recovery）。

---

## 区块模板（复制以下骨架到文末追加，不要改动历史区块）

```
## Session N — YYYY-MM-DD · <主题>
- **Session Time**:
- **Executor**:
- **Goal**:
- **Files inspected**:
- **Changes made**:
- **Verification done**:
- **Screenshots / evidence**:
- **Problems found**:
- **Open issues**:
- **Recommended next step**:
```

---

## Session 2 — 2026-09-06 · Session 0 备份/探针准备，运行验证阻塞

- **Session Time**: 2026-09-06；入口与结束 HEAD=83dcdaa，原有工作区 15 文件 +135/-82；暂存区始终为空。
- **Executor**: Codex；用户明确授权「照着 Session 0 和它建议的做」。
- **Goal**: 先完成 Session 0，再进入 Chunk A 字体恢复；本次停在运行权限门，未开始产品字体修改。
- **Files inspected**: AGENTS、project-manager skill、PROJECT_STATE、active plan 状态/恢复主计划与问题矩阵/规范、VERIFICATION、Studio 架构、agy review skill；15 文件完整 diff；typography/font_system/tokens/control与surface QSS/theme_manager/main_ui_theme/themed_icons/studio_theme；原 inventory/test runner；随包 OTF name table。
- **Changes made**:
  - 15 个既有修改原样保存到 `tmp/ui-polish-recovery/session0-entry/files/`，配套 `entry.patch` 与 `manifest.json`（SHA256）。
  - `keep-checkpoint.patch` 只包含 7 个完整✅文件 + studio_export_ui 的 assets 路径/前景色 2 个 hunk；字段一刀切和全部⚠️/🔶留在工作区。
  - 新增 `scripts/verify_ui_polish_recovery_headed.py`：真实字体注册→应用字体→主题启动序；工程首页/识别页/设置/导出/快捷键五表面截图与 QFontInfo/raw face/源码哈希。全部配置/QSettings/合成内容隔离到 tmp；导出是无媒体合成 cue 的真实 widget，不作为 V2 或视频导出证明。
  - master §10 追加执行状态；BM-04/guidelines/PROJECT_STATE 纠正已过时的“on_accent 固定白”判断并标明运行阻塞。未修改任何产品代码。
- **Verification done**: 原有 Python 文件 AST 与 JSON 解析通过；新探针 AST 通过；`git diff --check` 通过。**Qt 测试 NOT RUN / headed NOT RUN / frozen NOT RUN / USER VERIFIED: NOT VERIFIED**。
- **Screenshots / evidence**: 本次无截图。静态证据与补丁在 `tmp/ui-polish-recovery/session0-entry/`；预期截图由新探针写到 `tmp/ui-polish-recovery/before/warm/`，不可把预期路径当现有证据。
- **Problems found**:
  1. `.venv-main` 存在，沙箱内 PySide6.QtCore 导入在 Shiboken DLL 被拒绝访问；不是缺 venv。
  2. 请求沙箱外运行已隔离的 `tmp/run_polish_tests.py tests/test_application_presentation.py` 被自动审批拒绝：CC Switch 代理 HTTP 403，API key 无权使用 `codex-auto-review`。未绕过拒绝，未调用其它执行通道。
  3. 选择性补丁 `git apply --cached` 被沙箱 `.git/index.lock: Permission denied` 阻止，未暂存/提交。
  4. 当前 `themed_icons.icon_role_color(on_accent)` 已等于 text_on_accent 且已有全主题测试；剩余工程卡普通态字面色在 `studio_theme.py:419`，不是 studio_hub.py。
  5. 随包 OTF name1=Source Han Sans SC Heavy/思源黑体 Heavy，name16=Source Han Sans SC/思源黑体，name17=Heavy；name2=Regular 是命名表信息，不能据此推断笔画字重。实际 Qt face 待探针。
  6. 旧 `tmp/application_polish_inventory.py` 未注册随包字体；不能沿用它的字体截图推断生产字体命中。
- **Open issues**: Session 0 的两文件基线测试、5 张 before、CTA effective font 和✅ checkpoint 均未完成。BM-01/02/03 保持 open；BM-04 只更正源码事实，不销号。
- **Recommended next step**: 修复/恢复审批代理权限并获得沙箱外 Qt/Git 执行许可后，先核对入口副本哈希与当前 diff（保留后来新增的工作），再依次：①两个指定测试分进程隔离运行；②运行新 headed 探针 `--phase before --theme warm`，实际读图并做 agy 评审；③核对选择性补丁并单独 checkpoint commit；④开始 Chunk A。不要将本次静态准备写成 Session 0 完成。
---

## Session 3 — 2026-09-06 · Session 0 完成，进入 Chunk A
- **Session Time**: 2026-09-06；用户恢复完全访问；入口83dcdaa，✅快照6adf5a8。
- **Executor**: Codex。
- **Goal**: 完成 Session 0，再实施字体恢复。
- **Files inspected**: 原15文件哈希再次核对，无变化；测试/harness/字体和QSS调用链。
- **Changes made**: ✅选择性补丁单独提交6adf5a8（8文件66+/35-）；截图探针修正无媒体fixture与本机不稳定的额外font查询；不混入⚠️/🔶。
- **Verification done**: presentation 6/6、theme_manager 4/4；五表面Windows headed全部采集；QFontInfo显示正文400实际Heavy，CTA13px/500/styleHeavy/30px；agy字体4.5/可读性5/整体5分。
- **Screenshots / evidence**: `tmp/ui-polish-recovery/before/warm/run-20260906-201657/`（5张PNG+inventory.json）；`tmp/ui-polish-recovery/agy-before.txt`。
- **Problems found**: 前次审计只看weight遗漏真实Heavy面扩散正文；CTA高度还受后置QSS影响（非52）；额外QRawFont/exactMatch探针native AV，移除后五表面成功，此故障不能当产品回归。
- **Open issues**: BM-01/02/03/04仍未关闭；未提交⚠️/🔶保留；未跑EXE；USER VERIFIED: NOT VERIFIED。
- **Recommended next step**: 按master新Chunk A边界，先正文与Heavy标题分面、字重token化，再回归与headed对比；CTA尺寸留Chunk B。
