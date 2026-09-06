# 2ByteASR Application-Wide UI / UX / Motion Polish Pass

## Goal

按用户 2026-09-05 新定义，交付从 Home、工程库、Studio 到设置和弹层一致的桌面创作工具体验。
Studio 首个可见帧布局正确；控件语义、尺寸、前景和 motion 统一；至少 Home、Application
Settings、Studio chrome 三个大表面明显焕新。原 Timeline-first 计划仅保留为先前工作记录。

## Non-goals

不改 EditSequence、播放时钟/mpv 所有权、Undo、ASR、Web Theme renderer、时间映射或用户数据
契约。不操作用户工程、reports 或真实 LOCALAPPDATA。保留进入本轮时已有的 9 个修改文件。

## Acceptance criteria

- A：Home/Library → Studio 连续 headed 帧，第一帧起无卡片堆叠、splitter/panel/font/theme 跳动。
- B：Home、Settings、Studio、Workshop/API 至少四个真实 surface，独立盲审 ≥8/10。
- C：Primary/Secondary/Ghost/Danger/Icon/Toolbar/Toggle 的正常、hover、pressed、checked、
  disabled、focus 和图标前景由同一语义系统决定；真实按钮状态截图。
- D：枚举、数值、模型、路径有 compact/preferred/expanding 宽度语义；Home/Settings/Inspector 验证。
- E：页面进入、Settings 开关、panel 展开收起具备克制且可中断的 motion；减少动画生效。
- F：切页/first-ready/主线程最长 stall/panel pacing/Timeline 播放前后数据；性能退化需纠正。
- G：下列 17 类 surface 完成 inventory、问题矩阵与迁移状态；相关回归、文档和分块提交完成。

## Current state

- HEAD/dist 基线 64bce08；工作区留有上一轮 Timeline 相关改动，尚未 headed 验证。
- `.venv-main` 实际存在；沙箱内 Shiboken DLL 拒绝加载，沙箱外 Qt/pytest 导入通过。
- 用户三图保留为原始问题证据。独立 agy 首次调用 Authentication required + 沙箱目录/网络错误，
  按 skill 不重试，采用独立审查 Agent 直接读图 fallback，明确标识评审来源。

## Tasks

- [x] M1 真实 dev app screenshot inventory、进入帧序列、性能基线；完成全局根因矩阵。
- [x] M2 Foundation：语义 tokens、Button/Field/Surface/Modal/Typography/Spacing/Motion。
- [ ] M3 Home/工程库、应用设置、Studio chrome 应用；first-frame 根因修复。
- [ ] M4 全局按钮/字段/popup 语义迁移及其他主要 secondary surfaces 收敛。
- [ ] M5 headed 交互/性能/回归测试、独立视觉迭代、逐条验收、文档/提交/完成归档。

## Verification strategy

用隔离 LOCALAPPDATA/QSettings 和 tmp 内合成工程驱动真实 MainWindow，不触碰用户数据。
先不改产品代码：harness 记录 Paint/Resize/LayoutRequest 与业务启动里程碑，逐帧记录真实时间，
不能将 16ms 定时器期望时间冒充捕获时间。独立性能 run 与截图 run 分开（grab 会影响主线程）。
单测按文件独立 offscreen 进程；headed 用 windows backend；像素/geometry 断言与截图互补。
独立视觉评审只给截图和用户目标，不给实现细节。EXE 若重建须 frozen identity 复核。

## UI inconsistency matrix / Inventory

| Surface | Surface/button/field/spacing/type/radius/foreground/popup/dialog/motion | Evidence / migration |
|---|---|---|
| Home / Project Library | 待 runtime inventory；用户图显示离场卡片单列与 CTA 图文前景冲突 | 原图 1/3 |
| New Project | 待审计 | pending |
| Recognition page | 方案字段 Expanding、action 层级松散 | 原图 2 |
| Recognition progress | 待审计 | pending |
| Model Workshop | 待审计 | pending |
| API configuration | 待审计 | pending |
| Studio full view | layout restore 时序待捕捉 | pending |
| Inspector | 待审计 | pending |
| Studio AI panels | 待审计 | pending |
| Export dialogs | 待审计 | pending |
| Application Settings | 无 IA、裸表单、Save/Cancel、About 裸排 | 原图 3 |
| Shortcut Settings | 待审计 | pending |
| Project dialogs | 待审计 | pending |
| Message/confirm dialogs | 待审计 | pending |
| Empty states | 待审计 | pending |
| Loading states | 待审计 | pending |
| Error states | 待审计 | pending |

## Findings

- M1：`tmp/application-polish/before/` 15 张真实 surface 截图覆盖上述 17 类（空态/新工程合一，
  loading 在 enter 序列）。Windows headed，1600×960 logical / DPR 1.75；真实 Qt 和 mpv，
  隔离合成工程。第一次 harness 缺 `__main__` 导致 multiprocessing 错误，已修 harness 重采，
  该错误不是产品证据。工程库过滤 `/tmp/`，故 fixture 在数据入口提供真实工程摘要以保持隔离。
- first-frame 实证：首张 Studio 内容 upper=[280,844,430]，下帧才 [0,1564,0]；hub 隐藏发生在
  布局恢复前。侧栏 hide 后 QSplitter 延后几何计算，尚未 settle 就进入媒体初始化；不存在
  单纯加 0ms show 定时器可以保证的边界。hub 独立浮层仅父 resize 定位，加上隐藏页初始
  viewport=100 时按 360px 设 hero maxWidth 并异步 rebuild，是卡片堆叠的结构根因。
- CTA 根因已定位：`themed_icons.icon_role_color(on_accent)` 固定白；hub QSS 又硬编码
  `#1F1408`，普通 Primary 才消费 `text_on_accent`。需统一角色，不能只改按钮文字。
- 其他共性：control_qss 6px radius/28~32 height 与 page 38/40/44 混用；AnimatedButton 每个实例
  三个 shadow 动画且不读 reduceMotion；CollapsibleFrame 动画可从 16777215 maximumHeight 起步，
  showEvent 再改高度；Settings 为单列无 IA 的 QDialog，About 信息挤占主体。
- 初始独立 fallback：用户错误进入帧 1.2/10，方案区 4.2，Settings 3.8；正常库辅助 5.7。
  首帧验收必须包含旧页离场；亮橙深色前景比全白更合适；设置分节、元数据降权、减少全粗体。

- 现有 design/control_qss 已全局消费，但与页面 ID selectors、局部 stylesheet 并存；不能只增加
  一个覆盖层就宣布消除视觉孤岛，需按语义迁移实际调用点。
- open_project 在恢复布局前先切 toolbar 模式并隐藏 hub；无保存布局时把默认布局放进 0ms 回调。
  这是待验证的时序风险，尚不作为已证明根因。

## Decisions

- 本计划替代旧计划的 Timeline-first 范围优先级，不清除既有未提交的时间线工作。
- 不复制新的 ThemeDefinition 契约；基于当前主题建立语义别名和少量共享 presentation helpers。
- 不在截图前编辑产品代码；先完成 M1 再实施。

## Blockers

无实施阻塞；agy 通路不可用，独立直接读图 fallback 继续。

## Progress

- 2026-09-05：读取用户完整要求、项目入口、现有主题/布局/设置链，建立本轮计划与隔离验证策略。
- 2026-09-06 M2：tokens 扩充 onAccent/pressed、4 档半径/3 档高度/5 类字段宽度；共享 Button
  state generator 与 surface QSS；Settings 四区重排；图标 onAccent 对齐主题且禁用态使用 disabled。
  DialogSurface 局部 f-string sheet 收到共享 surface builder；AnimatedButton 移除每实例三路
  shadow effect 动画。QCheckBox 勾形缺失另一个真根因=assets 路径少一级，已修。
- M3 进行中：StackAll 布局拥有库/工作区矩形；原子绘制边界内完成布局；首轮改后连续帧 upper
  自第一张 Studio 起即 [0,1564,0]、workspace=[582,260]，后续帧不跳。Home 字段有界，toolbar
  低频命令收菜单、隐藏重复时间码显示、Inspector surface 扁平化。
- R2 工具栏调整曾在 QSplitter.addWidget 发生访问异常，根因=重组无父对象的 layout items；
  toolbar layout 在创建控件前挂载 timeline_host 后同流程成功。修复后 offscreen 主题套件通过。
- 验证：新 `test_application_presentation.py` 6/6，`test_theme_manager.py` 全绿；headed R2 15 个
  surface 取证完成，独立盲审已派发。未据此宣称整轮验收完成。
