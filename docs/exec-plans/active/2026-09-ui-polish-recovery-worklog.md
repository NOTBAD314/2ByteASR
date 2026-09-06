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

