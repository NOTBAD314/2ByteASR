# 名称契约、播放头长尾与完成页继续验收

本轮承接 `cli-playhead-html-20260912-r6`，已修改实现并构建新的完整独立包。**完成页、名称契约和导出回归通过本轮对应验证；严格播放性能和正常 AI 应用／保存／重开闭环仍未通过，不能称三个问题全部解决。** 当前状态以代码、实测和 [PROJECT_STATE](../../../PROJECT_STATE.md) 为准，[活动计划](../../../exec-plans/active/2026-09-12-name-playhead-receipt.md) 保持开放。

运行入口：[新 2ByteASR.exe](../../../../dist/name-playhead-receipt-20260912-r1/2ByteASR/2ByteASR.exe)。须保留同目录全部资源，不能单独复制 EXE；未替换根默认启动器，未 push。

| 构建身份 | 实测值 |
| --- | --- |
| 代码提交 | `96830567982ed376084eb1b72803016e38af4412`；此后仅文档与验收证据更新。 |
| SourceSHA / 输入数 | `be435c60a9d3b5ae9c7c637956629c71bc21a271e02a3ef61d58bba21c483bdd` / 570。 |
| EXE bytes / SHA-256 | 12,348,697 / `f0265a0f1612bda6b61056162f7e3fe1dac482fd6fdc3920e06e2bc56b8ee43d`。 |
| 构建过程 | 完整 PyInstaller onedir，216.722 秒，UTC `2026-09-12T04:22:32Z`；隔离 dist/work/cache，保留既有包。 |
| Build Truth | 570 输入、558 原文件、293 编译模块、1 spec、4 主题资源，差异 0；[原结果](evidence/build-truth-r1.json)。 |
| 完整目录 | **16,264 文件，1,769,303,756 bytes**；[逐文件 bytes/SHA-256 清单](evidence/package-files.json)，[摘要与保留文件核对](evidence/package-summary.json)。 |

`git_dirty=true` 如实记录构建时文档及用户已有修改；不能仅凭它判定包内源码漂移。实际输入与包内代码由 Build Truth 逐项核对。源码结果和 `packaged=true` 的新 EXE 结果在下文分别列出。

完整目录清单 SHA-256 为 `4fadeadba6aa67dbb3e777513ef7e1cf1d5c4c78f1f99f6f996f62dec5421a2c`，为最后一次验收之后的目录快照，包含随启动追加的运行日志。[验收后 Build Truth](evidence/build-truth-final.json) 再次确认同一 SourceSHA、570 输入和零差异；根启动器、默认包 EXE、用户修改的旧 README 的前后 SHA-256 均相同。旧交付目录与 `dist-prev-*` 未移动、删除或覆盖。

用户直接提供的上轮 README 本地修改保留。未找到字面名 `README(3).md` 的文件，实际阅读用户指定的 README 与请求附件，不声称读过不存在的文件。所有本轮验收写入 `tmp/name-playhead-receipt-20260912/` 隔离目录；原日志只读取证，未修改用户项目、字幕、配置或原片。

## AI 名称：历史请求确有名称，旧适配器验证了错误层级

指定请求 `fbbc674ba397498e8d0d0c91ba017d81` 使用 DeepSeek / `deepseek-v4-pro`，generation 2，73.625 秒后以 `provider_error` 失败，没有取消。原响应是 22,032 字符的 fenced JSON，顶层为 `candidates`；三个 `generated_source` 都仅含 `WebTheme` 包装，内层 `name` 都是合法字符串，长度分别为 4、4、5。旧适配器把包装层传给 `WebThemeDocument.from_dict`，于是报告缺少根层名称。**模型没有漏写名称，也没有证据表明保存时丢失了名称。**

| 取证项 | 结论与边界 |
| --- | --- |
| 名称边界重放 | 已正确展开三个独占 `WebTheme` 包装，保留原名称及全部视觉字段。 |
| 历史原稿整体有效性 | 仍不通过：原 `motionSpec.tracks[1].to.rotationY=180` 与 `[2].from.rotationY=-180` 超过既有 ±80 上限。未改原动画、未放宽验证器。 |
| 原文本规范化 SHA-256 | `dd24838abc058226d3a315e8415333554d214ceb2e63765690c00552d8ff0a63` |
| 历史磁盘字节 SHA-256 | `fd1b3e7bee2a9814a2aefde2a82754f6ae09f8fb5376092382ab0d8a466471e1`；旧 Windows `write_text` 的 LF/CRLF 转换导致与文本哈希不同。现写入 UTF-8 bytes，记录与实际文件字节一致。 |
| 历史调用栈 | 仅有 `request_creative_options → accept_authored_set → adapt_candidate → from_dict → validate` 五帧；没有完整历史格式化 traceback。本轮重放 traceback 另存，不冒充历史。 |
| operation 取证 | 留存的 `d822a6de616a485b948db02d0a5fb670` 是终态 controller 身份，失效处理会更换该值；原 Provider 活跃阶段 operation 未单独留存，无法反推。 |

安全摘要：[修前取证](evidence/safe-summary-before.json)、[修后重放](evidence/safe-summary-after.json)、[测试与已知限制](evidence/ai-verification-summary.json)。原始响应及私有内容仅保留于原日志和本轮临时副本，未复制到本归档。

当前具体 UI 落点是 `twobyteasr/studio_theme_draft.py:538` 的 `ThemeDraftController._failed`：先核对 operation/generation/工程，再将原异常 message 写入阶段提示、demo label 和 `ai_preview`，并附 request ID 与重试提示。旧失败 message 原样来自包装层验证的“主题缺少 name”，不是完成页或保存按钮重新生成的错误。当前输入验证器提供具体 `generated_source.name` 等字段路径与恢复建议；链接摘要的 `replay.traceback` 保存本轮完整重放栈，历史只有列明的五帧，二者不混用。

### 统一输入和保存契约

- 输入边界只迁移已知独占 `{WebTheme: {...}}` 包装以及 `theme_name` / `display_name` / `title` 别名；混合包装被拒绝。内部只使用规范 `name` 和稳定 `id`。
- `name` 必须是 1–80 字符的非空白、单行字符串；容器、null、数字、控制字符和超长名称明确拒绝，不强转、不截断。外层候选缺名时可同步合法的内层名称，显式非法类型仍拒绝。
- 当其余主题结构有效而名称缺失时，最多进行一次批量 metadata-only repair，仅携带必要路径和身份，不发送完整视觉源码或字幕。重复、未知候选、非法类型以及取消后返回不得覆盖当前请求；仍缺名可得到可编辑的 `AI主题-…` 回退名并记录事件。
- 已有合法 `id` 保留，仅缺失时从视觉内容确定性派生，不把名称、说明作为身份；重命名和精修保留已有身份。主题库及归档保存前完整验证主题与 recipe；主题库以临时 JSON、fsync、`os.replace` 原子发布，主题归档还会重读 JSON/HTML 后再发布。不能把归档的写后重读保证泛化给主题库。同步名称不改字体、颜色、HTML、CSS 或 MotionSpec。
- fenced JSON、普通 JSON、JSONL 和旧分节协议共用解析边界；多个 final 被拒绝。草稿控制器的 `receive/_ready/_stage` 核对 Provider operation、generation、阶段和取消状态；`_concepts_ready` 为审核恢复允许重复进入，不声称所有回调都恰好一次。

DeepSeek 当前 chat 传输保持 `response_format.type=json_object`；完整技术 schema 写入提示并由本地 validator 执行，**不声称 DeepSeek 服务端执行 OpenAI strict schema**。支持的 Responses 路径实际发送 schema。接口能力依据：[DeepSeek Chat Completion](https://api-docs.deepseek.com/api/create-chat-completion)、[JSON Output](https://api-docs.deepseek.com/guides/json_mode)。持久边界决策见 [ADR 0028](../../../adr/0028-theme-metadata-input-and-publication.md)。

播放热路径已只读核查：准备后的规范对象和已保存 id 不会每 tick 重复生成身份。原始无 id payload 在不同 cue 的冷准备中仍可能再次计算同一个确定性 id，后台缓存可复用；不能把这描述成所有旧工程仅在载入时迁移一次。首次冷路径中的重复计算未作为本轮播放优化扩展。

### 已运行的名称与技术契约测试

| 验证 | 实际结果 |
| --- | --- |
| `test_theme_metadata_contract.py` | 40 passed，0.64 秒。 |
| 修前集成对照 | 从 `794eb62` 导入六个旧集成模块，同一新增测试为 25 failed / 15 passed，0.91 秒；部分失败是新增符号不存在，不把它们算作 25 个独立历史行为缺陷。 |
| 相关 8 文件 | 73 passed，覆盖创作解析、结构化输出、operation 回调、主题身份、主题流水线、动画、编译器及主题管理。 |
| MotionSpec 交付语法 | 新增 12 项修前均失败；修后连同名称、动画和创作文件合计 80 passed，1.34 秒。 |
| 完整 authored 技术契约 | 新增 27 项中 26 项先失败、1 项原已通过；补齐共享契约后，连同相关文件 121 passed。覆盖实际 Provider 请求提示、GSAP 空 stage、HTML 安全语法、色彩/材质字段、MotionSpec 与三稿结构要求。 |
| 既有面板测试限制 | `test_theme_v2_panel.py` 本轮 2 failed / 1 passed；旧源码同两项失败，涉及旧 generation fixture 与 12 秒渲染超时，未算本轮名称回归。 |

以上测试集合有重叠，不能相加为独立用例总数。缺名 repair、fallback 改名保存重开、取消后立即新请求的竞争目前由注入客户端／本地归档／控制器测试覆盖；本轮真实 Provider 都返回合法名称，不能冒称真实正常窗口或最终包已走完 fallback 和迟到竞争全链。Windows 字体句柄占用曾令复用 pytest 临时目录清理失败，随后使用唯一目录复验；未删除用户字体。sandbox 首次阻止 Shiboken DLL 导入的尝试不算测试执行，获准后用同一实际 Qt 环境执行，未替换产品模块。

### 正常 AI 入口：七次真实调用，最终包得到预览但被视觉审核拒绝

以下均由正常窗口和 QTest 事件进入真实 Provider，使用合成字幕、合成画面及隔离配置；审计明确 `real_user_click=false`、`user_verified=false`，不把自动操作称为用户亲验。

| 请求 / 临时目录 | 耗时 | 已证实结果 |
| --- | ---: | --- |
| `a55d056cdd794b98980048df041db02d` / `normal-ai-source` | 38.906 秒 | 三稿名称合法。复合 class 选择器如 `.paper-text.main` 不在既有有限语法内；原错误混淆语法错误和宿主保护。新增共享语法 schema、示例及准确错误路径，不放宽 matcher。21 条轨道中独立检查出 7 条不合法选择器，其余字段另行检查。 |
| `a0c74b80d0984179a649ce54de56ff4b` / `normal-ai-source-r2` | 49.188 秒 | 三稿名称合法；A 稿 track 4 的 `to` 比 `from` 多 `rotation`，违反已明确要求的相同属性集合。未本地补零或改原稿。 |
| `4476630069394587b30a79d546de0d06` / `normal-ai-source-r3-opacity` | 35.5 秒 | 使用另一个仅 opacity 的约束 brief；名称、MotionSpec 通过，但三稿自建宿主 stage 结构，GSAP 的 stage 必须为空这一既有验证正确拒绝。不能用这个简化 brief 证明原完整要求。 |
| `7be5f52c4b1a4d7ebebcf8b2f9551356` / `normal-ai-source-r4-full-contract` | 58.984 秒 | 恢复原完整 brief；三稿各自完整技术校验通过，但 B/C 的标签树相同，整组被既有 DOM 多样性检查拒绝。未生成实际预览。 |
| `40ee72fabf35427397282a66b295fda4` / `normal-ai-source-r5-full-feedback` | 54.187 秒 | 完整 brief 加上上次结构失败反馈，三稿各自技术通过，B/C 仍都是四个平级 div；整组失败。名称合法、原始响应文件与 ledger SHA-256 一致。 |
| `3be8fff6697849ff904006ded04f73fc` / `normal-ai-source-r6-structural-brief` | 51.547 秒 | 追加折角/折缝、金属切片/棱线、珐琅上下缘的具体分组设计指导，三稿标签结构终于不同；C 的 `.top-glow span` / `.bottom-thickness span` 后代选择器违反已明确的单 class 语法，未到预览。 |
| **最终 EXE** `661bcccc171345f689bb850d6eba8944` / `normal-ai-final-exe` | **53.703 秒** | 保留完整 brief 并加入上轮具体选择器错误反馈。三稿名称和完整技术契约通过，实际产生 **15 张预览**；两名执行者逐图审核后均拒绝全部三稿，未选用、应用、保存或重开。 |

六次源码响应落盘字节与记录 SHA-256 一致，名称均合法；安全分析见 [正常 AI 首轮 MotionSpec 摘要](evidence/normal-ai-r1-motion-safe-summary.json)。完整作者契约已补齐并回到原完整 brief；JSON Schema 不能证明 from/to 键集合相同、DOM 多样性或实际像素，既有 validator 和视觉审核继续负责这些门。

最终包请求的 [15 张原始预览、真实评分和安全摘要](evidence/normal-ai-final/README.md) 已归档，包内身份与上表一致。A「折纸墨印」、B「金属切面」、C「柔和珐琅」实际正文呈现空心／碎笔画、左上角偏置，B 左侧和 C 上缘装饰裁切；主执行者的主题／色彩／材质／构图／字体评分分别是 A `4/6/4/3/3`、B `4/6/4/3/3`、C `3/6/3/2/3`。记录为 `reject_all`、`selected_id=null`，没有填写假通过分数。

原稿与生成 artifact 核对表明：三稿均作者声明 Cubic11、400、58px、白字，根为 relative inline-block，没有声明底部居中；原始 HTML/CSS/MotionSpec/appearance 没有在适配时被替换，字段相同不等于原始 JSON 字节或最终像素相同。偏置有原稿依据，**空心／碎笔画的具体字体光栅原因尚未通过 computed-style 与隔离渲染确定**，不能全部归因于模型。退出帧 A/B/C 的 alpha 均为 0。既有审计程序不处理 reject-all 后续路径，空 selected_id 导致 `runner_passed=false`；应用子进程正常退出码 0。这是审核后的审计断言，不是 Provider 失败，也不是完成应用。生成→预览成功与应用→保存→新进程重开未完成分别保留。

最终 A 的未经改写原稿仅作为播放性能夹具，标明“技术有效、视觉已拒绝”；它不代表正常 AI 入口已选用或写入正式主题库。原始 Provider 响应、完整私有 ledger 和凭据均没有复制到归档。

已配置的 Grok CLI 具有文本 `--prompt-file`，但没有已记录的图片 JSON 文件输入，官方说明 headless 不读 stdin；正常入口自动附带当前合成画面时，完整契约的命令长度会超出 Windows 上限。agy 帮助列出 stream-json stdin 和 schema 文件，却未找到输入消息及图片块的官方结构定义，未猜协议或修改适配器。Gemini API 未配置可用凭据；没有新增账号、读取凭据内容或绕过认证。这些是备用正常生成通路的限制，不能作为名称契约测试证据。

## 完成页与实际导出 receipt

对照[用户本轮完成页截图](evidence/user-completion-reference.png)，旧主操作行末尾 stretch 将按钮留在左侧，预览顶部对齐又无法与更高信息栏底线对齐。现宽屏两栏以输出路径值底线对齐，预览保持 16:9；底部两主按钮全宽均分、逻辑高度 60 px，次操作采用同种控件。窄窗上下排列且可滚动，长名称显示省略号并可查看完整 tooltip。

旧耗时在 GUI 收到成功回调后取整数。现共享瞬态 receipt 从 UI 派发任务时起，以 monotonic 记录准备、编码、完整文件验证，至最终原子发布成功；显示一位小数，不计后续 GUI 排队延迟。receipt 跨 prepared job、native 回退及 advanced→static 嵌套调用共享；未修改队列、工程、settings 的持久化 schema。

| 显示值 | 数据来源 |
| --- | --- |
| 大小 | 最终文件真实 bytes，按十进制 MB 显示。 |
| 平均码率 | 最终 `ffprobe.format.bit_rate`，用 `文件 bytes × 8 / format.duration` 交叉核对；差异大于 1% 使用计算值并留证。包含音频和封装开销，不使用 NVENC 目标值或单独视频流码率。 |
| 时长不可用 | 缺失、非正数、NaN 或无穷值不生成伪造码率。 |
| 成功事实 | 最终文件发布完成后才建立成功 receipt；后续通知、trace 或临时清理异常保留成功事实并记录 warning。 |

最终发布增加无覆盖竞争保护：未授权覆盖时，Windows 使用原子且不覆盖已有目标的 `os.rename`；其他平台使用同文件系统 `os.link` 创建不存在的目标，再清理暂存文件。只有明确覆盖才用 `os.replace`。发布前做最后取消检查；发布之后的观察回调异常不会擦除 receipt，也不会触发再次编码回退。仍依靠现有单 worker / `_running` 门限制导出重入，不宣称已新增完整的导出 generation 拒收机制。

发布竞争及回调测试先有明确失败，再修后验证：receipt/发布三文件 **23 passed，0.34 秒**；相关队列、覆盖和回退用例 **5 passed，0.30 秒**。详见 [原子发布安全摘要](evidence/export-publication-safe-summary.json)。

### 源码正常入口：125% / 150% / 200% DPI

每次均从正常入口真实导出，再检查宽、中、窄窗口；实际设备比例分别为 1.25、1.5、2.0。

| DPI | 结果 | receipt 耗时 | 证据目录 |
| --- | --- | ---: | --- |
| 125% | 62 / 62 项通过 | 11.047 秒 | [completion-source-125](../../../../tmp/name-playhead-receipt-20260912/completion-source-125/) |
| 150% 复验 | 62 / 62 项通过 | 11.109 秒 | [completion-source-150-r2](../../../../tmp/name-playhead-receipt-20260912/completion-source-150-r2/) |
| 200% | 62 / 62 项通过 | 11.266 秒 | [completion-source-200](../../../../tmp/name-playhead-receipt-20260912/completion-source-200/) |

三次成片均为 80,903,943 bytes、57.55 秒，最终容器码率 11,246,421 bps，独立计算 11,246,421.268 bps；界面显示 **80.9 MB / 11.2 Mb/s**。与截图里旧单位口径的数值不强行凑齐。

| 窗口逻辑尺寸 | 实测布局 |
| --- | --- |
| 1440 × 830 | 卡片 1160 × 478；预览 537 × 302，预览与路径值底部均为 y=331；两主按钮各 545 × 60。 |
| 1040 × 760 | 卡片 992 × 467；预览 453 × 255，两主按钮各 461 × 60。 |
| 710 × 780 | 卡片 654 × 902；预览 596 × 335；两主按钮各 596 × 60 上下排列，滚动上限 170，无横向溢出。 |

Enter / Esc、复制输出目录、实际完整名称 tooltip、模拟默认播放器与 Explorer 启动失败后的可见反馈、真实 Explorer 选中最终文件、临时移走成片后的播放/定位反馈、返回剪辑和再次导出设置均通过；每次行为只触发一次。次按钮实际为 82 × 30，未根据代码中的 minimum 值虚称其达到 36 px。

首次 150% 发现旧 QSS 覆盖 `setFixedHeight`，主按钮实际只有 46 px；失败目录 `completion-source-150` 保留，修正后重新真实导出验收。边框 1 px 已计入几何审计。回归另发现成员 `actions` 遮蔽 `QWidget.actions()`，改为 `primary_actions` 后原字段布局用例通过。

本地实际读图覆盖 150% 宽/窄、125% 窄窗操作、200% 宽窗。agy 图片外传被自动审批审查拒绝，未绕过，也未声称获得 agy 外部视觉通过；几何、交互和本地读图证据按各自范围记录。

## 源码三路导出、独立解码与取消

三条路径均使用正常入口。下表的“导出耗时”与完整审计进程 wall time 分开，不能混用：

| 路径 | 导出耗时 | 审计进程 wall time | 结果 |
| --- | ---: | ---: | --- |
| 普通字幕 native | 11.663 秒 | 30.329 秒 | 通过，`source-native/verified.mp4` |
| 静态特效 static | 29.502 秒 | 48.413 秒 | 通过，`source-static/verified.mp4` |
| HTML 动画 | 111.544 秒 | 131.920 秒 | 通过，`source-html/verified.mp4` |

详见 [source-checks.json](evidence/source-checks.json)。这些是源码结果，最终包独立复验见后文。

[独立完整解码](../../../../tmp/name-playhead-receipt-20260912/full-decode-source/result.json) 对三条新输出确认 1920 × 1080、60 fps、3453 帧、单调 PTS、57.55 秒；最后三帧索引 3450/3451/3452 与对应 PTS 均存在且画面哈希不同。解码音频 SHA-256 一致，20 个 cue hold 位置具备实际烧入像素。像素存在检查使用底部 530 px 与原视频差值阈值，不等于 OCR 或完整审美验收。

三条新成片的 SHA-256 与上轮 `tmp/cli-playhead-html-20260911/final-media-r6/result.json` 对应 native/static/html **逐字节相同**，本轮实际输出未改变上一交付的字体、PTS 或已修动画阶段。历史 2026-09-11 HTML 参照的 68 个采样点差值也未变：最大 MAE 仍为 4.6264134565，每点 MAE 变化为 0。该历史差异继续保留，**不把它写成旧参照严格像素相等门通过**。

[源码真实取消](../../../../tmp/name-playhead-receipt-20260912/source-cancel/result.json) 在实际 HTML renderer 运行中取消：279.840 ms 返回，原输出副本 SHA-256 不变，9 个所属进程全部退出，暂存渲染目录无残留。取消测试对象均在本轮临时目录，不拿用户原成片做破坏性试验。

另从正常 Studio 导出按钮、开始按钮和“安全取消”按钮完成 [源码取消审计](../../../../tmp/name-playhead-receipt-20260912/source-cancel-normal-r3/result.json)：**27/27 通过，442.567 ms**，空成功 receipt、无成功/失败信号、23 个实际导出所属进程退出，正常关窗后全部观察到的应用子进程也退出。界面先正常接受不存在的目标；真实 HTML composition 开始后，审计才在同一目标以独占创建写入旧输出副本，随后按正常取消。这是明确的竞争夹具，没有绕过界面校验或修改 overwrite。前两次审计的归属误判、命名管道路径解析错误均保留，不算生产失败或通过数据。

## 源码回归与 P6.2 正常入口

按文件独立进程执行的首批 15 份回归 JUnit，最终 **75 passed、0 failed/error/skipped**。扩展到 20 个文件后的最终合计为 **101 passed、2 failed**，见 `regressions/aggregate.json`；两个失败如下。覆盖导出取消、ASS 字体单位、caption runtime、receipt、字段布局、PTS、材质/预设字体、对象字幕动画、裁切映射、双轨播放、Studio 导出、字体、队列与缓存。`summary-initial.json` 保留初次字段布局失败，后续 `summary.json` 只代表最近一次批次；最终以各文件 JUnit 的 aggregate 为准，不把重跑重复计数。

后续扩展回归的两个失败与上述 75 项分开保留，均已用本轮起点 `794eb62` 的全部应用 Python 模块经只读 git archive 导入复现，依赖环境与非 Python 资源仍使用本机版本；未改源码或测试：

| 用例 | 本轮现象与旧基线结果 |
| --- | --- |
| `test_p62_media_ingest::test_child_process_instrumentation_records_hidden_duration` | 后台日志队列尚未落盘，测试立即 `read_text` 报文件不存在；ENV 路径仍被尊重。旧基线同样失败，0.96 秒。 |
| `test_web_playback_validation_cache::test_same_cue_seek_during_capture_discards_old_pixels` | fake Session 缺少 worker 先调用的 `live_text`，连续三次 AttributeError 后退出，未进入 seek 捕获断言；旧基线同样失败，2.41 秒。 |

对应测试和直接实现文件在 `794eb62..HEAD` 无差异；证据为 [P6.2 旧基线日志](../../../../tmp/name-playhead-receipt-20260912/regression-p62-baseline-approved.log) 与 [Web cache 旧基线日志](../../../../tmp/name-playhead-receipt-20260912/regression-web-cache-baseline-approved.log)。这些用例未过，不以“旧问题”替换为通过结论。

[源码 P6.2 正常入口 result.json](../../../../tmp/name-playhead-receipt-20260912/source-p62/result.json) 的 **22 / 22 门通过**：空白启动、真实媒体导入就绪、native 播放器就绪、素材尺寸/时长、波形、同名 XML 自动配对、初始锁定、锁定刀片无效、解锁后 10 刀、撤销/重做、重新锁定、隔离保存、图结构与 XML 保存、正常重开得到新的项目对象并等待 `on_ready`、重新就绪的 native 播放器、恢复的锁与 XML、真实 filmstrip 像素、Qt 和 native 独立截图。

启动 fixture 已确认为空；异步创建/打开接口以 `on_ready` 和新对象身份验收，不复用旧 controller 的 running 状态。filmstrip 12 条、解码 14 次、0 错误；审计交互阶段 2.743 秒，整个进程 11.239 秒。媒体派发 0.4994 ms 仅是派发耗时，不是“媒体全部就绪”耗时。配置、项目、TEMP 和 QSettings 均隔离，关闭自动保存与 Provider 探测。

## 最终 EXE：完成页、导出、P6.2 与取消独立复验

三组 DPI 均从新 EXE 正常窗口真实压制后执行，实际 DPR 为 1.25 / 1.5 / 2.0，每组宽、中、窄合计 **62/62** 检查通过。布局和交互项目与源码一致；根执行者实际读取了 150% 宽屏、125% 中窗、200% 窄窗滚动到底的截图。表中耗时为 receipt 的开始→发布值，和脚本测到成功回调的耗时明确区分。

| 来源 / DPI | receipt 秒 | 原始宽 / 中 / 窄 / 窄窗操作区截图 |
| --- | ---: | --- |
| 源码 125% | 11.047 | [宽](evidence/source-completion-125/completion-wide.png) · [中](evidence/source-completion-125/completion-medium.png) · [窄](evidence/source-completion-125/completion-narrow.png) · [操作区](evidence/source-completion-125/completion-narrow-actions.png) |
| 源码 150% | 11.109 | [宽](evidence/source-completion-150/completion-wide.png) · [中](evidence/source-completion-150/completion-medium.png) · [窄](evidence/source-completion-150/completion-narrow.png) · [操作区](evidence/source-completion-150/completion-narrow-actions.png) |
| 源码 200% | 11.266 | [宽](evidence/source-completion-200/completion-wide.png) · [中](evidence/source-completion-200/completion-medium.png) · [窄](evidence/source-completion-200/completion-narrow.png) · [操作区](evidence/source-completion-200/completion-narrow-actions.png) |
| 最终 EXE 125% | 11.172 | [宽](evidence/frozen-completion-125/completion-wide.png) · [中](evidence/frozen-completion-125/completion-medium.png) · [窄](evidence/frozen-completion-125/completion-narrow.png) · [操作区](evidence/frozen-completion-125/completion-narrow-actions.png) |
| 最终 EXE 150% | 11.344 | [宽](evidence/frozen-completion-150/completion-wide.png) · [中](evidence/frozen-completion-150/completion-medium.png) · [窄](evidence/frozen-completion-150/completion-narrow.png) · [操作区](evidence/frozen-completion-150/completion-narrow-actions.png) |
| 最终 EXE 200% | 11.422 | [宽](evidence/frozen-completion-200/completion-wide.png) · [中](evidence/frozen-completion-200/completion-medium.png) · [窄](evidence/frozen-completion-200/completion-narrow.png) · [操作区](evidence/frozen-completion-200/completion-narrow-actions.png) |

![最终 EXE 150% 宽屏完成页](evidence/frozen-completion-150/completion-wide.png)

各截图目录的 `result.json` 保留实际 receipt、62 项结果及逻辑坐标；窄窗顶部预览可随滚动离开视口，所有操作可达，不把滚动后的顶部裁出称为内容溢出。源码及新包共六次完成页的真实文件均为 80,903,943 bytes / 57.55 秒 / 11,246,421 bps，计算交叉误差约 0.0000024%。新包三次 GUI 完成回调约 6.2–6.4 ms，未计入界面压制耗时。

| 路径 | 上轮 r6 导出秒 | 本轮源码导出秒 | 最终 EXE 导出秒 / 进程 wall 秒 | 新包比 r6 | 10% 退化门 |
| --- | ---: | ---: | ---: | ---: | --- |
| 普通 ASS | 11.620 | 11.663 | **11.349 / 28.247** | −2.33% | 通过，上限 12.782 秒 |
| 静态高级 | 28.606 | 29.502 | **29.393 / 46.403** | +2.75% | 通过，上限 31.467 秒 |
| 完整 HTML | 110.590 | 111.544 | **112.387 / 131.980** | +1.62% | 用户未为此路设 10% 门，保留实际值 |

正常入口、相同 57.55 秒素材、同配方和相同冷 HTML 渲染条件；按独立进程串行测量，没有其他测试或构建并发。这里比较的是任务导出耗时，不是整个审计进程，也没有拿上轮 HTML 热缓存 18.189 秒混比。每条单次观测满足本轮门，不是多次统计 benchmark。

[最终包检查汇总](evidence/frozen-r1-checks.json) 中 P6.2 **22/22** 通过，流程包含正常导入、波形、filmstrip、XML、锁定刀片、10 刀、撤销/重做及保存后新项目对象重开；进程 10.661 秒。[正常取消](evidence/frozen-cancel-normal.json) **27/27** 通过，491.101 ms 返回，原输出副本和源文件保持、导出进程树退出、无成功 receipt 或暂存目录。该取消夹具与源码同样只操作隔离目标。

[最终包完整独立解码](evidence/full-decode-frozen.json) 和 [源码补充逐帧 PTS](evidence/source-pts-grid.json) 确认：三路各 3453 帧、1920×1080、60fps、全部 PTS 严格递增且逐帧落在 `i/60` 网格，源码网格误差为 0；最后三帧不重复、解码音频 SHA 一致。三路本轮源码／最终包／上轮 r6 文件字节完全相同：

| 路径 | 成片 SHA-256 |
| --- | --- |
| 普通 ASS | `2a84d514b205a306258a73835940fa86c9418b20f887943998e53c2344ac41df` |
| 静态高级 | `88cd179f4dc0a68dfbb043b566e63395a124b8dacf712f612f6eae6ca2e00321` |
| HTML | `3ab893d3edb60f65a8bfeb27243bc3a3936e3690f5aea0b6eb4d08d0d351ec51` |

这证明本轮没有改变这些已验证成片中的 Heavy900／单行、确定性动画与尾帧结果；不把它扩展为任意新 AI 字体均正确，也不覆盖之前未过的旧 HTML 像素等价门。

### 暂停与拖动跳转：意图保持，实际视频帧 PTS 门未通过

源码与最终包的 native / HTML 各 56 次正常入口操作，均保持暂停状态、Clock 请求落点与最终位置确认；但 **56 次中 mpv 实际视频帧 PTS 可用数均为 0**。`T5_first_target_frame` 的既有 position fallback 不是独立视频帧观测，不能把 `all_target_frames=true` 解读成视频 PTS 门通过。此组实际 DPR 为 1.75，125/150/200% 覆盖来自独立完成页和播放矩阵，不混称此组也覆盖三 DPI。

| 场景 | 暂停单点确认 P95 ms | 播放单点确认 P95 ms | 指针反馈 max ms | heartbeat max ms | 结果 |
| --- | ---: | ---: | ---: | ---: | --- |
| [源码 native](evidence/source-seek-native.json) | 45.417 | 47.112 | 8.467 | 40.152 | 视频 PTS 门未通过 |
| [源码 HTML](evidence/source-seek-web.json) | 68.825 | 48.463 | 37.893 | 66.950 | 视频 PTS、指针一帧、50ms 心跳门未通过 |
| [最终 EXE native](evidence/frozen-r1-seek-native.json) | 38.482 | 39.435 | 12.511 | 34.135 | 视频 PTS 门未通过 |
| [最终 EXE HTML](evidence/frozen-r1-seek-web.json) | 55.693 | 57.482 | 18.851 | 50.686 | 视频 PTS、指针一帧、50ms 心跳门未通过 |

快速跳转和拖动 coarse/release 的各组分位数在链接 JSON 中完整保留。seek 过程包含暂停和离散位置跳跃，不把该场景的移动 paint 间隔并入下面的正常 1× 连续播放门。

## 播放头：保留失败数据，严格门未通过

现态 112 cue 双轨 HTML 基准的 handler P95 7.532 ms，移动 paint P99 34.978 ms / max 52.119 ms，旧 50 ms 门与新严格门均未通过。分层探针捕获一个 45.796 ms 间隔，其中 gen2 GC 占 28.645 ms，Qt paint 本身约 0.4–0.55 ms；另有时钟两处 elapsed 精度不同导致重复目标位置的可控失败测试。这些是已证实线索，不意味着所有长尾根因已关闭。

本轮最小 overlay 使用异步 QWidget 更新，不新增第二时钟，不使用同步 repaint，也不删特效。播放期间延后自动 gen2 GC，私有内存相对增长 128 MiB 时触发检查；该值不是内存硬上限，检查为每秒一次，暂停/隐藏/关闭恢复，显式收集仍可能发生。

短测 32 cue 后仍出现 P99 34.787 ms / max 40.626 ms，故没有提前宣布严格通过。首次源码长测因按 wall time 提前停止，实际只覆盖 **999 段 / 1998 个双轨 cue**，最后位置 224864 ms；该次 P99 / max 为 36.326 / 49.740 ms，heartbeat max 39.412 ms，内存增长 67.5 MiB。**它不算 1000 cue 通过，原失败记录保留，正确覆盖的复验另列。**

修正后的源码长测持续正常播放 225.366 秒，最终实际位置 225270 ms，覆盖 **1000 个不同片段、双轨 2000/2000 cue**，含尾退出共 1001 个边界；未 seek、重复尾段或加速计数。HTML 全部保留，DPR=1.5。边界 paint P99 **43.127 ms**、最大 **63.324 ms**、边界/普通 P95 差 **11.619 ms**，三项未通过；heartbeat max **43.263 ms** 通过。暂停后 seek 112874 ms，落点误差 0；GC 私有内存增量约 68 MiB，暂停恢复阈值。此长测为 light 探针，不能声称有同次完整 GIL/Qt 栈；最终包另做 detailed 长测。

长测使用真实媒体的 stream-copy 延长副本和 1000 个独立字幕时间片段，正文语义不对应这段重复画面。拼接 PTS 接点令媒体平均帧率约 59.9942，原素材为 60；不是主动降低视频帧率。30 秒时间轴视窗正常跟随，未把全长压缩到一屏隐藏播放头。实际 20 cue 工程配方矩阵另列，不能用密集语料夹具代替全部真实状态。

### 实际静态高级字幕的重复光栅

六组真实配方矩阵进一步复现约 211 ms 的静态字幕长尾。同条件 detailed 复测达到 222.635 ms；后台完整光栅后又启动逐层光栅，静态空轨道根本不会在 `sync_time` 中使用这些动画层。最差窗的 worker 栈集中在 Qt `_draw_soft_path` / `drawPath` 与 outside stroke，GUI 提交同时发生长等待。它不是 `_trace_frame_sample` 的诊断成本：该静态分支没有调用此函数。

`9683056` 仅对“空 tracks 且无 effect_layers”跳过重复分层，保留最初完整静态 composite；空轨道但带 GLITCH/RGB_SPLIT 等后处理仍沿旧路径。独立审查发现并排除了最初过宽守卫的材质丢失风险。可见画布与修改前 settled 图在 125/150/200% 的最大通道差为 2/2/1（255 级），没有大于 2 的通道；属于不同合成顺序取整的判断是代码推断，**不声称逐字节相同**。原 byte-exact 失败日志保留，实际像素门明确为最大差≤2；真实非空动画、Fidelity 恢复及隐式后处理保留检查通过，新检查连同绑定共 8 项通过。

修后同条件 detailed：边界 P99 **209.573→173.631 ms**，移动最大 **222.635→198.957 ms**，heartbeat 最大 **187.150→110.457 ms**；GUI static commit 最大 **100.513→5.548 ms**、rescale 最大 **80.335→1.500 ms**。去除冗余的效果明确，但四项严格门仍失败。剩余最差窗聚焦首遍完整 Qt 光栅；Python watchdog、GUI/worker 栈及 Qt/native 事件只能定位重叠窗口，不能进一步证明究竟是哪一个 native 锁、GIL 持有或 OS 调度原因。没有把 Python 采样冒充 ETW/WPR 内核证据。

### 最终包实际场景与长测

最终包六条件均核对 `packaged=true`、9683056 和 SourceSHA `be435c60…`，没有并行构建／渲染／其他测试。原项目20条cue保持原文及时间；双轨是明确复制到第二speaker的40条实际cue，全部有区间内采样。DPR、实际字幕 renderer、session/timeline/scope 选中和整侧栏显隐均核对实际值，不只根据传入参数填表。

| 最终包场景 | DPI / 可见面板 / 选中 / 探针 | 边界 P95 ms | 边界 P99 ms | 全移动 max ms | heartbeat max ms | 边界−普通 P95 ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 普通单轨 | 125% / 无 / 否 / light | 18.506 | 20.936 | 30.164 | 18.907 | 1.299 |
| 普通双轨 | 200% / 两侧 / 是 / light | 20.788 | 26.019 | 27.468 | 26.376 | 3.767 |
| 静态单轨 | 150% / 列表 / 是 / detailed | 65.148 | 92.225 | 167.554 | 97.913 | 46.056 |
| 静态双轨 | 125% / 属性 / 否 / light | 63.448 | 80.068 | 96.776 | 68.776 | 45.313 |
| HTML单轨 | 200% / 属性 / 否 / light | 29.310 | 90.814 | 116.746 | 78.606 | 8.442 |
| HTML双轨 | 150% / 两侧 / 是 / light | 31.679 | 57.325 | 99.247 | 87.689 | 13.415 |
| 新生成A，32段/64cue | 150% / 两侧 / 是 / light | 25.845 | 28.236 | 37.095 | 36.656 | 6.085 |
| 完整1000段/2000cue | 150% / 两侧 / 是 / detailed | 31.755 | 39.482 | 108.781 | 86.122 | 11.908 |
| 同包1000段轻量对照 | 150% / 两侧 / 是 / light | 32.619 | 41.880 | 76.341 | 59.507 | 12.266 |

要求为边界 P99≤20、全移动最大≤33.4、心跳≤50、边界/普通 P95差≤4。普通两组仅 P99 未过；静态和 HTML 四组四项全未过；新 AI 三项未过、心跳通过；两个同包1000测四项全未过。源/包六条件完整对照、同源码八组对照（基线加七个独立关闭项）及逐组失败键见 [播放详细表与证据](evidence/playback/README.md)。源实际六条件为静态守卫前的阶段，最终静态单轨用 detailed；不能把不同探针、不同阶段的单次观测算作严格因果百分比。

最终1000 detailed 是一次连续1×播放，完整2000/2000cue，保留全部HTML，末cue结束后才结束；不是循环少量cue凑数。最差 **108.781ms** 的同次窗口（媒体70187→70280ms）里，`apply` 为74.540ms、compositor同步73.724ms；其中 GUI线程的 **Gen2在+13.709→+75.356ms，持续61.647ms**，回收105对象。私有内存相对增长135,507,968bytes已触发128MiB策略恢复；Python `audio_graph` 生成器只是在触发时被采样到的栈，不能把整个耗时归于音频签名计算。+86.947ms回到compositor/eventFilter，+108.781ms播放头才paint。审查初次筛选漏了 `python_gc_start` 名称，已据同次原始事件更正，未沿用“无GC”判断。

该480事件完整窗口和最终静态 **167.554ms** 的503事件窗口随播放证据归档；后者仍含高级分层soft path/stroker与GUI fidelity/geometry/publish交错。这里是相关的Python/Qt/native观察时序，不能把它们称为内核调度证明。详细探针本身会增加内存与时序开销，128MiB是定期恢复触发值而非硬上限。

针对这一新疑点，额外执行同包／同DPR／同夹具的 **light 对照**，连续225.307秒、2000/2000cue。其私有内存增量70,782,976bytes，未耗尽预算，播放时Gen2仍推迟，暂停恢复；结果依然四门全未过（见表）。该对照支持详细探针会影响策略触发，但不能解释全部长尾。没有删除detailed失败，亦不把light缺失的Qt/native/watchdog/worker阶段用另一轮记录拼接；所有44组阶段结果和明确无效／未完成的早期样本都保留。

同次light的76.341ms最差窗口仅记录0.240ms的Gen0，没有Gen2；详细层未启用，因此不能沿用另一轮的GC栈解释该空窗。完整80事件时序同样保留。各次诊断默认关闭，普通播放不会写这些日志；详细长测817,118事件、轻量长测125,362事件均在1.5M探针上限以内，这个上限并不等于低内存开销保证。

## 修改文件与提交

本轮源码起点为 `794eb6254052012c7c67ac9a7a0bcf83c8c123a4`。分块里程碑包括 `e4debbd` 完成页、`e025b72` 名称契约、`0538fe3` 最终取消检查、`73ad21c` ADR 冷路径限定、`e89d660` MotionSpec 语法、`0fe837c` QWidget 成员冲突、`fd9d5c2` 播放探针与 overlay、`12933d5` 无覆盖发布与 receipt、`0c94c19` P6.2 正常入口审计、`0c903c3` 完整作者契约与正常 AI 审计、`eb8736d/7504b09/fd17254/aea27d8` 实际播放覆盖及详细采样、`5835857` 正常取消审计、`9683056` 纯静态重复分层守卫与像素回归。所有发布代码在构建前已提交。

完整按路径分组的变化清单见 [delivery-file-inventory.json](evidence/delivery-file-inventory.json)，列出基线、生成时 HEAD、全部提交、源码／测试／文档／证据文件；这是带生成时间的快照，不使用自引用的最终提交哈希。排除用户上轮 README 修改及 `dist-prev-*` 备份；gitignored 的 tmp/dist 二进制由独立包清单记录。

| 范围 | 主要实现文件（相对仓库根） |
| --- | --- |
| 名称输入、Provider 与身份 | `twobyteasr/theme_metadata.py`、`web_theme.py`、`structured_output.py`、`caption_creative_pipeline.py`、`studio_ai.py`、`studio_theme_draft.py`、`style_presets.py`、`web_theme_compiler.py` |
| 完整作者契约 | `twobyteasr/authored_theme_contract.py`、`caption_material_direction.py`、`theme_motion.py` |
| 完成页、receipt 与原子发布 | `twobyteasr/export_success.py`、`export_validation.py`、`studio_export_ui.py`、`studio_render.py`、`advanced_renderer.py`、`static_caption_export.py` |
| 播放头与静态光栅 | `twobyteasr/transport_cursor_overlay.py`、`playback_gc_budget.py`、`studio_playback_flow.py`、`studio_timeline.py`、`studio_ui.py`、`studio_live_canvas.py` |
| 实际入口与分层审计 | `twobyteasr/*_audit.py`、`playback_probe.py`；`scripts/verify_normal_ai_entry.py`、`verify_p62_normal_entry.py`、`verify_playback_tail.py`、`verify_preset_export.py`、`verify_export_cancel.py`，逐个准确路径在完整清单中，不以此通配符代替清单。 |
| 有意义的新增回归 | `tests/test_theme_metadata_contract.py`、`test_motion_delivery_contract.py`、`test_authored_delivery_contract.py`、`test_export_receipt_statistics.py`、`test_export_publication_ownership.py`、`test_playback_gc_budget.py`、`test_playhead_elapsed_source.py`、`test_transport_cursor_overlay.py`、`test_static_live_no_duplicate_layers.py` |
| 文档 | PROJECT_STATE、studio/packaging 架构、ADR-0028 与索引、当前活动计划、新交付 README 与归档索引；用户修改的旧交付 README 没有纳入提交。 |

## 仍未通过及证据边界

| 门 | 实际结论 |
| --- | --- |
| 正常 AI 完整闭环 | **未通过**。源码六次未达预览；最终包第七次三稿及15帧成功，实际视觉拒绝，未应用、正式保存或新进程重开。真实缺名 fallback 全链、取消后立即新请求竞争也没有新增正常 UI 证据。 |
| 严格连续播放四门 | **未通过**。源码及新包六实际条件、最新 AI 夹具和长测分别保留分位数／最大值；不存在“全部场景通过”。静态首遍 Qt 光栅仍有长尾，未证明具体 native 锁或 GIL 根因已闭合。 |
| 暂停真实视频帧 PTS | **未通过**。mpv 未提供实际帧 PTS；Clock / media position 只证明请求和播放意图。源码及新包 HTML 的一帧指针反馈、50ms 心跳门也未过。 |
| 历史 AI 原稿完整恢复 | **未通过**。名称包装已修，原 `rotationY ±180` 仍非法，未改作者动画以过门；完整历史 traceback 与活跃 Provider operation 未留存，只能明确缺失。 |
| 新 AI 视觉与未选中编辑框 | **未通过／待定位**。新三稿碎笔画具体光栅原因未证明；播放暂停截图即使选中 ID 为空仍出现橙色 handles，不能宣称无选中视觉状态正确。 |
| 旧 HTML 参照严格像素等价 | **仍未全通过**。本轮与 r6 三路成片字节相同，旧参照入场差异未消除；静态 LIVE 新旧合成最大通道差≤2，也不称字节等价。 |
| 扩展既有测试 | **保留失败**。根20文件101通过/2失败；AI旧面板2失败；静态旧P9B两桩缺少resolved_caption失败在撤回守卫后仍复现。各集合重叠，不相加或改写为通过。 |
| 外部视觉审核 | agy 请求被自动审批拒绝，采用本地实际读图；无 agy/Gemini 外部读图通过证据。 |

已通过门为名称与作者契约对应自动测试、完成页几何/交互/真实统计的源码及新包三DPI、三条输出完整解码、P6.2、正常取消、普通/静态≤10%性能回归和完整包 Build Truth。活动计划不移入 completed。

## 已执行命令与复验入口

以下是本轮实际使用的入口；临时结果目录已存在，重跑时须使用新的隔离输出目录。源码用 `.venv-main/Scripts/python.exe`，Qt 单测按文件独立进程并设置 `QT_QPA_PLATFORM=offscreen`；UI 审计使用正常 headed 环境。

```powershell
.venv-main/Scripts/python.exe tmp/name-playhead-receipt-20260912/build_isolated.py
.venv-main/Scripts/python.exe scripts/verify_studio_build_truth.py dist/name-playhead-receipt-20260912-r1/2ByteASR/2ByteASR.exe --output tmp/name-playhead-receipt-20260912/build-truth-r1.json
.venv-main/Scripts/python.exe tmp/name-playhead-receipt-20260912/run_delivery_checks.py --stage frozen-r1 --exe dist/name-playhead-receipt-20260912-r1/2ByteASR/2ByteASR.exe p62 native static html dpi125 dpi150 dpi200 seek-native seek-web
.venv-main/Scripts/python.exe scripts/verify_export_cancel.py --output tmp/name-playhead-receipt-20260912/frozen-cancel-normal --project tmp/preset-export-20260911/html.2byteproj --old-output tmp/name-playhead-receipt-20260912/source-native/verified.mp4 --exe dist/name-playhead-receipt-20260912-r1/2ByteASR/2ByteASR.exe
.venv-main/Scripts/python.exe tmp/name-playhead-receipt-20260912/verify_final_media.py --stage frozen --native tmp/name-playhead-receipt-20260912/frozen-r1-native/verified.mp4 --static tmp/name-playhead-receipt-20260912/frozen-r1-static/verified.mp4 --html tmp/name-playhead-receipt-20260912/frozen-r1-html/verified.mp4
```

源／冻结 AI 的具体 prompt/hash/参数在 [AI 安全记录](evidence/normal-ai-final/README.md)，播放命令与配置随 [播放证据](evidence/playback/README.md) 保存。运行这些真实 Provider 入口会调用已配置服务，本轮未安装新工具、未绕过认证。
