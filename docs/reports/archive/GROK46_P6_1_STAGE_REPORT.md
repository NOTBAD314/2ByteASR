# GROK-4.6 P6.1 阶段报告 — Timeline / 批量替换 / 工程库 / 主页 / 弹窗收尾

日期：2026-08-23 · 分支：`feature/subtitle-studio` · 前置：`GROK46_P6_STAGE_REPORT.md`

**未 git commit / stash / reset。** 基线是 P6 dirty tree。本阶段只修可用性问题，不堆新能力。

截图与数据：`tmp/p61-accept/`

自动化：`tests/test_p61_stage.py` **8 passed** · `scripts/verify_p61_stage.py` 真开窗口截图

---

## 一、总览

| # | 诉求 | 状态 | 证据 |
|---|------|------|------|
| P0 复核与定位 | **COMPLETED** | 见第二节 Root Cause |
| P1-A V1 移到波形正上方（方案 A） | **COMPLETED** | `timeline.png` / `studio.png`：字幕轨 → V1 → 波形 |
| P1-B Premiere 媒体轨组 | **NOT STARTED** | 成本高于方案 A，按任务先做 A，不 scope 爆炸 |
| P1-C 拖时间轴高度视频不抢先跳变 | **COMPLETED** | `workspace_splitter.setOpaqueResize(False)`；拉伸 3/2；timeline host min 260 |
| P1-D 默认可见区域 | **COMPLETED** | 主窗 min **1080×640**；1366/1600/1920 缩窗复核右侧面板仍在 |
| P2-A 输入即搜索 | **COMPLETED** | 输入「尼奈」180ms debounce 出 2 条，无需点「预览」 |
| P2-B 结果区边界 / 标题 | **COMPLETED** | `findResultFrame` +「找到 N 处」+ 卡片描边 |
| P2-C 顶部空白压缩 | **COMPLETED** | 查找页 2×2 栅格 + 选项换行，不再跟 AI 页抢高度 |
| P2-D 结果区吃主要空间 | **COMPLETED** | 结果 stretch=1，列表 min 280；可勾选 / 点击定位 |
| P2-E 三页签各自布局 | **COMPLETED** | Tab `Maximum`，AI 选项 2 列；查找页不再被 AI 撑出大空白 |
| P2-F 边框间距 | **COMPLETED** | toolDialog 4px 直角系 + 结果卡片边框 |
| P3-A 新建工程 = 空白 Studio | **COMPLETED** | 不再弹文件框；`media.path==""`；无字幕 |
| P3-B 新建 / 打开 分清 | **COMPLETED** | 工程库：新建工程 / 导入工程 |
| P3-C 空白 Studio 空状态 | **COMPLETED** | 预览区「导入媒体」+ 拖入提示；隐藏 mpv HWND |
| P3-D / P6-A 工程库「剪辑助手」 | **COMPLETED** | 无项目时建空白工程并切到剪辑助手页签 |
| P4-A 默认尺寸 | **COMPLETED** | min 1080×640；`_apply_sane_initial_geometry` 按 availableGeometry −16px |
| P4-B 右侧面板裁切 | **COMPLETED** | context min 320；初始 splitter 320/680/320；横向可滚 |
| P4-C 弹窗圆角 | **COMPLETED** | 工具窗 `toolDialog` 4px；`QDialog` 20px → 4px |
| P5-A 按钮底色 | **COMPLETED** | `softAction` / header 按钮实心底 |
| P5-B 「字幕工作台」去屎黄 | **COMPLETED** | 与「开始生成字幕」同高 52 / 同 8px 圆角；主题色而非屎黄 |
| P5-C 卡片 / 开关对比 | **COMPLETED** | 词库/当前内容 elevated surface；Switch 用 theme.text |
| P5-D 删除无意义顶栏色块 | **COMPLETED** | `headerStatus` 隐藏且不进布局 |
| P6-B 主页入口接线 | **COMPLETED** | 既有 clicked 仍在；工程库剪辑助手已打通 |
| P6-C 导航 | **COMPLETED** | 工程库 ↔ 空白 Studio ↔ 剪辑助手 ↔ 批量页 footer CTA |
| 验收脚本 | **COMPLETED** | `tmp/p61-accept/evidence.json` |

---

## 二、Root Cause

用户五张 live 截图对应的真实原因，不是“再加一个功能”：

1. **V1 在最顶、离波形太远**  
   Timeline 原先把视频轨画在 ruler 下面，字幕轨在中间，波形钉在底部。粗剪时刀、Q/W、I/O 都在波形附近，V1 却在另一头。

2. **批量替换必须点「预览」**  
   查找页为了迁就 AI 清理页的高度，输入区被 `addStretch` 撑出大空白；`textChanged` 只改计数，真正搜列表绑在「预览」按钮。

3. **拖 Timeline 高度时视频先跳**  
   竖向 `QSplitter` `opaqueResize=True`，每一像素都重排 mpv HWND。原生窗口比 Qt 控件更早、更猛地变尺寸。

4. **「新建工程」= 打开文件**  
   Hub 主按钮接到 `import_media_dialog` / `open_project_dialog`，没有「空项目」路径。`StudioMedia.validate()` 曾经不允许空 path。

5. **工程库「剪辑助手」没反应**  
   按钮在 Hub 工具栏是可见的，但 workspace 被 `studio_empty` 盖住；槽函数假定已有打开的工程，Hub 状态下直接 return。

6. **默认窗口裁切**  
   min 1180×740 在 1366×768（任务栏后约 728 高）已经超屏。`_apply_sane_initial_geometry` 还再减 80px 然后 `max(740, …)` 把高度钉死。右侧 context 初始 sizes 加总 1860，被压到 1320 后低于内容最小宽。

7. **屎黄 CTA / 浮字按钮 / 顶栏色块**  
   `studioFooterButton` 写死 `#f4e7c7`；大量 `outline`/`softAction` 透明底；`headerStatus` 绿药丸还在。

8. **工具弹窗套大圆角**  
   `APP_QSS` `QDialog { border-radius: 20px }` 套在查找/设置/取色这类桌面工具窗上。

---

## 三、Timeline 轨道顺序修改

**方案 A（已落地），方案 B 不做。**

钉死底部媒体带：

```
字幕轨 A / B / C  （viewport 内，空间够时贴在 V1 上方）
V1 视频
（可选 candidate lane）
音频波形
```

实现：

- `_pinned_bottom_height()` = V1 + 候选条 + 波形
- `_video_track_rect()` / `_candidate_lane_rect()` 从 canvas 底往上算
- `_track_viewport()` 只给字幕轨滚动
- `_speaker_track_height()` 不再把波形高度减第二次
- 字幕轨能放下时从 viewport 底往上堆，贴住 V1
- 点选忽略 pinned 区域，避免点到波形却拖字幕

默认 Timeline 高度：2 轨 320 / 5 轨 380，避免 V1 把字幕轨挤没。

未做完整 Premiere「媒体组」折叠行，避免改 hit-test / 锁定 / razor 语义。

---

## 四、批量替换交互修改

- `QTimer` 180ms debounce：`find/replace/scope/options` 一变就搜
- 「预览」保留为立刻刷新
- 查找页紧凑栅格，结果框 `findResultFrame` 吃剩余高度
- 空查询显示「输入查找文字后显示匹配数量」，不清成假「没有匹配」
- 结果行：`时间码 / 原文 / 替换`，可勾选，点击 `select_cue`
- 三页签不再共享死高度

验收：输入「尼奈」→ `preview.count()==2`，`status==找到 2 处`，全程没点预览。

---

## 五、新建工程流程修改

| 入口 | 行为 |
|------|------|
| 新建工程 | `create_blank_project()` → 空 `StudioMedia(path="")`，进 Studio |
| 导入工程 | `open_project_dialog()` 选 `.2byteproj` |
| 空白预览「导入媒体」/ 工具栏 + | `import_media_dialog()`；若当前是空项目则 `_attach_media_to_current` |
| 工程库「剪辑助手」 | 无项目：建空白工程并切到「剪辑助手」；已有项目：展开该页签 |

空项目不 `video.load`、不生成波形。拖入媒体才挂接。

---

## 六、默认窗口 / 裁切 / 弹窗

- 主窗 **minimum 1080×640**（原 1180×740）
- `_apply_sane_initial_geometry`：`availableGeometry − 16`，默认仍 1320×880
- 还原几何若大于当前屏幕则丢弃，避免再次裁切
- context min 320；upper splitter 初始 320/680/320
- 工具面板允许横向滚动
- `QDialog` 圆角 20 → 4；查找/设置/填充/字体/说话人/取色 = `toolDialog`
- 品牌卡片（工程库 hero、主页卡）仍保留圆角

---

## 七、主页视觉修改

- 去掉 `studioFooterButton` 屎黄，改主题 elevated + 8px，与 primary 同高
- header `softAction` 实心底
- `homeContentProfile` / `homeBatchGlossary` elevated + 强边
- 卡片内 `muted` 用 `text_secondary`，开关 `SwitchControl` 用 `theme.text`
- `headerStatus` 不再进入顶栏

未把 `settingsSurface` 整块涂底：那会打乱识别卡在高窗口下的 stretch（既有 IA 测试也证明这一点）。层级改在卡片上。

---

## 八、无响应按钮修复

工程库右上角「剪辑助手」：

- Hub 工具栏**不隐藏**该按钮
- `_open_clip_assistant()` 在 hub / 无项目时先 `create_blank_project`，成功后再切页签
- 验收：`clip-assistant-tab == 剪辑助手`，`hub-clip-assistant.png` 右侧已是剪辑助手表单（XML / 分析 / I/O）

其它入口（字幕工作台、开始生成、高级设置、选择素材、导入 XML、分析录播、将 I/O 加入候选）保持原接线，本轮没有改成空槽。

---

## 九、Changed Files（本轮 P6.1）

- `twobyteasr/studio_ui.py` — 轨道钉底、空项目、剪辑助手、默认 Timeline 高
- `twobyteasr/studio_workspace.py` — splitter 跟手、导入媒体、空预览、context 宽
- `twobyteasr/studio_find_replace.py` — live search + 工具化布局
- `twobyteasr/studio_text_tools.py` — 结果行原文/替换
- `twobyteasr/studio_project_controller.py` — 空白工程、挂接媒体
- `twobyteasr/studio_project.py` — 允许空媒体 path（既有）
- `twobyteasr/studio_highlight_ui.py` — 空白工程文案
- `twobyteasr/studio_theme.py` — toolDialog / 空预览
- `twobyteasr/theme_manager.py` — CTA、卡片、4px 对话框
- `twobyteasr/main_ui_theme.py` — 去屎黄、QDialog 4px
- `twobyteasr/ui.py` — 窗口 min / 屏幕自适应
- `twobyteasr/ui_widgets.py` — Switch 主题字色（既有 P6.1）
- `twobyteasr/application_settings.py` — toolDialog + 初始尺寸
- `twobyteasr/color_picker.py` — toolDialog
- `tests/test_p61_stage.py`
- `scripts/verify_p61_stage.py`

---

## 十、Screenshots

目录：`tmp/p61-accept/`

| 文件 | 内容 |
|------|------|
| `home.png` | 主页：header 实心按钮、footer 双 CTA 同高、无顶栏色块 |
| `home-1366.png` / `home-1600.png` / `home-1920.png` | 三档分辨率 |
| `hub.png` | 新建工程 / 导入工程 分离；剪辑助手在工具栏 |
| `blank-studio.png` | 空白 Studio + 中央「导入媒体」 |
| `hub-clip-assistant.png` | 从 Hub 点剪辑助手后的页签 |
| `timeline.png` / `studio.png` | V1 在波形正上方 |
| `studio-1366.png` / `studio-1600.png` | 缩窗，右侧工具面板仍在 |
| `find-empty.png` / `find-nynay.png` | 查找空态 / 输入尼奈后 2 条结果 |
| `evidence.json` | 轨道几何、匹配数、窗口 min、splitter opaque |

说明：offscreen 抓图缺少中文字形，查找页 tab/文案会显示成方块；逻辑数据在 `evidence.json`（`找到 2 处`、count=2）。真机 Windows 字体正常。

---

## 十一、验收对照

### A Timeline — COMPLETED

- V1 在波形正上方（方案 A）
- `opaqueResize() is False`，拖动时视频 HWND 不再逐像素抢先缩放
- `timeline.png`：A 轨 → V1 → 波形

### B 批量替换 — COMPLETED

- 输入即搜，预览按钮不是唯一入口
- 结果区明显大于输入区
- 空态 / 有结果两张图

### C 新建工程 — COMPLETED

- 不弹已有工程选择框
- `media.path==""`，`cues==[]`，`_project_view_state==open`

### D 无响应按钮 — COMPLETED

- Hub「剪辑助手」进入空白 Studio + 剪辑助手页签
- 空白预览「导入媒体」可见可点

### E 默认窗口 — COMPLETED（模拟缩窗）

- 1366 / 1600 / 1920 抓图
- 高级设置按钮 `clipped: false`
- Studio 右侧 context width 430（min 320）

### F 主页视觉 — COMPLETED

- footer 两钮同高（抓图 76/76）
- 字幕工作台不再是屎黄
- headerStatus hidden

---

## 十二、Known Issues

1. **方案 B（媒体轨组）未做** — 按任务：B 成本高就先 A。
2. **offscreen 中文字形缺失** — 验收图 tab/文案呈方块，不代表真机 UI。
3. **既有 IA 测试仍失败（非本轮引入）** — `test_header_mascot_tracks_header_height_and_reaches_divider`（吉祥物固定 76 vs header 96）、`test_home_recognition_cards_use_tall_window_space_without_moving_action_bar`、`test_home_content_profile_and_batch_glossary_share_tall_space`。用原始 `1180×740` 复跑同样失败。本轮没有为了让它们变绿去改吉祥物或识别卡 stretch。
4. **字幕轨很多时仍要滚动** — V1/波形钉底，多轨从 viewport 顶滚动；这是方案 A 的预期，不是回归。
5. **空预览文案在 HWND 主题下对比一般** — 导入按钮是实心 primary，可点；若还不够醒目，下一轮再把 empty host 做成独立 surface。
6. **P0-B i18n 动态句** — P6 已标 IN PROGRESS，本轮不拖延主路径。

---

## 十三、结论

P6.1 把 P6 长出来的框架修到能顺手用：

- 时间轴像剪辑工具：字幕在上，V1 贴着波形
- 查找替换输入就能搜，结果区是主工作面
- 新建工程是空项目，不是打开文件
- 工程库「剪辑助手」有明确行为
- 默认窗口不再按 740 高卡死 1366×768
- 主页 CTA 不再屎黄，按钮有底，顶栏色块删了

**未 git commit。**
