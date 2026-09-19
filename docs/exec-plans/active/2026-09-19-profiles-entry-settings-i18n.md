# 2026-09-19 轮：识别方案独立化 + 进工程提速 + 设置即开 + i18n 补齐

## Goal

用户四问题闭环（优先级：方案串改 > 工程加载/设置响应 > i18n）：

1. **P0 识别方案串改**：方案能保存但参数不独立——改 A 则 B 也变。
2. **P1 进工程 ~5s 卡手**：进入工程后约 5 秒不能操作。
3. **P1 应用设置弹窗 ~1s 延迟**：取消入场动画 + 修真实初始化瓶颈。
4. **P2 i18n**：切英文/日文后大量界面未翻译。

最后按既有流程构建 EXE 入位 dist 并做最终验证。

## Non-goals

- 不给其他入口批量补弹出动画（用户明确）。
- 不动识别结果 schema / .2byteasr 工程格式 / settings 主 schema 的用户数据契约（profiles.json 是我们自己的存储，允许带迁移的版本升级）。
- 不做播放/识别运行时/工程存储的大范围改造，除非有阻断证据。

## Baseline（2026-09-19）

- HEAD=6de1dae，分支 feature/subtitle-studio，工作区仅 docs/PROJECT_STATE.md 未提交（保留）。
- dist/2ByteASR = 8c0a300（2026-09-18 18:17 构建，dirty=False），术语库 5 提交未入包。
- 用户日常入口 = 根 2ByteASR.exe → dist/2ByteASR/2ByteASR.exe。

## 根因查证（已完成的代码证据）

### P0 方案串改（Explore 代理 + 本轮复核）

- `ProjectProfile`（project_profiles.py:51-97）只存 recognition_plan + 3 个后端枚举 key + 少量字段；**无任何 API 身份字段**（provider/protocol/model/url/转写风格）。
- 全部 ASR 细参数在全局唯一 `RUNTIME_SETTINGS["models"]`（settings.py:19-32）。
- `_profile_configuration()`（ui.py:6124-6150）抓不到 API 细参数；`_apply_project_profile`（ui.py:6152-6189）不回填它们，llm_enabled/llm_config_ref 是死字段。
- 隐式全局写三处：工坊选模型即存（ui.py:4401）、API 预设使用即存（ui.py:4362）、每次识别启动先存（ui.py:7928）+ Studio 识别弹窗回写（ui.py:4053-4087）——任何方案下执行都覆盖共享槽。
- 识别执行层读全局（service.py:357-371 → resolve_provider_snapshot → configure_runtime_asr 模块全局），不读方案。
- store 层深拷贝无别名问题——**根因是数据模型（全局单槽），不是 Python 引用共享**。

### P1 设置弹窗

- 动画仅 180ms（SpringDialog.showEvent，main_ui_dialogs.py:166-182，MOTION_STANDARD_MS=180）；退场 120ms。
- 真瓶颈候选：`ApplicationSettingsDialog.__init__` 中 `load_build_identity()` ×2（application_settings_ui.py:150,153；build_identity.py:190-224 源码模式跑 git status --untracked-files=all + 全源码 SHA256，无缓存）+ ~850 行 QSS 两次应用 + prepare_controls/apply_ui_language 整树遍历。EXE 侧（frozen 有 build json）需实测。
- 每次打开全量重建（无单例/缓存）。

### P1 进工程 ~5s / P2 i18n

- 待实测计时（进工程分阶段）；i18n 机制在 twobyteasr/i18n.py（translate 中→英/日字典 + apply_ui_language 树遍历），覆盖率待盘点。

## Acceptance criteria

1. A/B 两方案（含嵌套参数差异）改 B 保存后 A 完全不变；重启保留；切换回填全部方案参数；未保存改动切换有明确处理；另存为/重命名/删除正常；A/B 启动识别实际生效参数不同（脱敏日志）；切语言后方案身份/选择不丢。存量方案自动迁移且可追溯。
2. 进工程：点击→反馈 ≤150ms；代表工程上主要编辑操作可用首次 ≤2s、进程内重进 ≤1s（达不到要报实测值与限制）；加载状态可见且有真实阶段；后台任务有代次防旧回写。
3. 应用设置：点击后窗口及时出现且控件可立即操作；连续点击只有一个窗口；快速开关无残留遮罩/焦点错误。
4. i18n：中→英→日→中切换，已打开页面与新建页面都正确；静态+动态（toast/进度/空态/弹窗）覆盖；布局在文本变长后不裁切；占位符/数字/格式保持。
5. 自动化测试覆盖：方案独立性/持久化/迁移、缓存失效、旧任务回写、翻译资源完整性。
6. EXE 构建 Build Truth 零差、冻结冒烟通过、最终 EXE 关键流程（方案 A/B、进工程、设置打开、语言切换）验证。

## Current state

- [x] 基线核对（HEAD/dist/工作区）
- [x] P0 根因查证
- [x] 设置弹窗链路查证
- [ ] P0 修复
- [ ] 进工程计时与修复
- [ ] 设置修复
- [ ] i18n 补齐
- [ ] 测试 + GUI 验证
- [ ] EXE 构建 + 最终验证

## Findings

（实施中追加）

## Decisions

（实施中追加）

## Blockers

- （已解除）最终 dist=dee825a。

## Findings（收口实录）

- P0 方案串改根因=全局单槽数据模型（非 Python 引用共享）；store 层深拷贝本来就对。asr_config 快照 v2+一次性 v1 备份；隐式保存只同步激活方案；脏态切换三选提示按钮身份按 QMessageBox 角色判定（文案已本地化不可比较）。
- 测试污染攻防（耗时长）：dev 模式 settings 根=仓库根；且 pytest teardown 后（monkeypatch 已撤销）控件销毁期存在一个未定位的尽力保存者会写真实 settings.json（HEAD 里 p0test 历史值同源）。per-test monkeypatch 撤销后收尾写入即泄漏 → 会话级 stable_settings_root 重定向（不恢复）根治。锁文件实验（msvcrt.locking）证明写入在进程内且吞异常。
- 设置延迟主因=load_build_identity 无缓存 ×2（源码模式 git status+全源码 SHA256）；动画 180ms 只是尾巴。
- 进工程：用户机门后 3.7s 空窗无法本地复现（F:盘/会话依赖）→ 交付插桩（MEDIA_RESTORE_SEEK/post_open_multitrack_sync/post_open_reload_edit_playback）而非盲修；本地冷开 3.9s 为本机口径（hydration layout_restore 705ms 为最大相）。
- i18n：harvest 实例化真实界面收集（836 en 缺口→618 静态可译+218 数据值）；ja 旧表 496 条 en 兜底补真日文；**冻结启动丢语言 bug**（源码正常冻结恒 zh：import 链早期钉死 i18n 缓存）→ invalidate_language_cache 重读+下拉同步；staging 隔离验证标题=スマート字幕ワークベンチ。
- 视觉复核坑：analyze_image CDN 同路径/同内容去重导致"旧帧误判"假阴性/假阳性混出；用程序化标签探针（截图瞬间读控件文本）双证据。
- 存量基线：test_ui_polish_round 2 失败（worktree 对照 6de1dae 同样失败，术语库改版后预期过期）非本轮引入。

## Decisions（收口）

- 方案快照不含密钥：DPAPI 按 provider+base_url 引用（快照只存身份）。
- PROFILE_RUN 只留 api_host(netloc) 等脱敏字段。
- 就绪门阶段文案带已用秒；无总量的阶段显示不定进度（既有进度条按 6 任务计）。
- test_ui_polish_round 2 存量失败不在本轮修（记入 KNOWN_ISSUES）。
- 不给其他弹窗批量加/删动画（用户明确）。

## Progress

- [x] 基线核对（HEAD=6de1dae→本轮 08f403b；dist 8c0a300→备份 dist-prev-8c0a300-prebuild）
- [x] P0 方案独立化（11 测试+headed 27/27+重启持久化 7/7）
- [x] P1 设置即开（dev 1000→110-140ms 稳态）
- [x] P1 进工程（分块 yield/预导入/计时/三插桩；本地冷开 3.88s/重进 0ms/最大停顿 1100→720ms）
- [x] P2 i18n（en 836→228、ja 兜底清零、冻结启动语言修复）
- [x] 构建：25255aa（Build Truth 零差+冻结冒烟 5/5）→ 冻结语言 bug → staging 08f403b（隔离验证 PASS）
- [x] swap 换入 dist：最终 dist=dee825a（第二层语言根因=方案 language 回灌已修；Build Truth 零差；实机 en 启动标题英文持续、隔离 ja 启动日文持续）
