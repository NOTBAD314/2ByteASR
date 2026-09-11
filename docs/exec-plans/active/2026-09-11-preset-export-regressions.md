# 字幕预设与生产压制回归

## Goal
对截图对应的真实 57 秒工程建立只读来源副本，逐字段定位预设→工程→预览→导出第一个数据损坏边界；修复字体/布局及 57517ms 解码失败，并以真实生产输出和冻结运行验证。

## Non-goals
不修改 ASR schema v7.18、MOSS/FireRed/Qwen、用户原工程/配置；不缩字号、扩框、跳失败帧，不降低画质冒充性能。

## Acceptance criteria
- [x] 保存七个样式边界完整 JSON 和逐字段差异、实际字体 face/weight/metrics。
- [x] 四应用范围明确字段覆盖、幂等、保存重开；15 CJK 原字号单行；正常旧项目不变。
- [ ] 首中尾、57517ms 真实 PTS 预检，CFR/分数帧率/VFR/start_time/trim/多轨与 worker 隔离回归。
- [x] 真实普通及高级样本成功生产导出、完整解码、帧数/时长/音画同步/首尾像素正确。
- [x] 三组同样本 benchmark 和硬件实际探测，明确阶段瓶颈及目标差距。（逐帧P95/独占GPU3D等未测项保留。）
- [x] 持久处理、有界资源、真实进度、失败/取消清理、验证后原子发布。（backend取消/重试已测，全部UI错误页组合未测。）
- [x] 独立新 EXE Build Truth 和进程内真实样本复测。
- [ ] 重现用户七字换行的首个数据变化；不凭现有split ID猜测合并。
- [ ] 补充真实预览worker重启/迟到专项、严格逐帧P95和GPU/队列遥测、扩展失败套件。

## Current state
最终实现c482ab2，独立包dist/preset-export-release-20260911，默认99df3e1保留。原始数据、逐字段diff、126项定向通过与扩展失败证据归档到[实测记录](../../reports/archive/2026-09-11-preset-export/README.md)。最终EXE普通12.121s、原内容静态高级31.373s、HTML228.746s，三份3453帧全部完整解码，20cue保持段均有烧录像素，尾PTS/音频hash正确。七字换行首个坏状态未重现，不宣称整项关闭；计划继续保留。

## Tasks
1. 保存源副本/哈希、全链快照、ffprobe/实际 PTS、旧失败证据。
2. 字体/预设/布局修复与语义、headed、生产渲染验证。
3. 导出解码契约、预检与可靠性；先完成真实输出。
4. 官方架构资料与三阶段 benchmark 驱动优化。
5. 冻结验证、文档与分阶段提交。

## Verification strategy
所有配置/缓存/测试输出隔离到 tmp/preset-export-20260911。Qt 测试逐文件 offscreen；UI 门使用真实 headed 像素。实测前后用相同媒体、尺寸、帧率及质量设置；未采集指标标未测量。用户目录只读，禁止向 Provider 发送工程/素材。

## Findings
- 像素验证同时证明 Qt 注册的 bundled font 对独立 FFmpeg 不可见：没有 fontsdir 时 `Source Han Sans SC Heavy,900` 被 DirectWrite 选为 Arial/MicrosoftYaHeiUI-Bold；给同一OTF后选为 SourceHanSansSC-Heavy。普通生产命令原来仅在调用者手填 font_directory 时传目录，已把 bundled 字体目录接入默认生产命令，不能用 benchmark 手填参数掩盖 UI 路径。
- video_export.compose_video 使用预览 VideoDecodePipe，请求 paused=True，每帧等待；中间 FFV1 后再烧录编码；所有 video_tracks（包括原样 V1）都强制合成。
- 错误字符串 READY 来自 snapshot.state 的兜底文本。原 worker 已返回 57517ms 帧（raw PTS 3451000），但 decode-ahead 同时置 eof；compose 在取得有效帧后仍无条件检查 eof 抛错。完整解码 3453 帧约 1.98s，最后 PTS 为 57.533333s，57517ms 有效；无损坏、无重启或握手串帧证据。生产路径已退出预览 replaceable mailbox，改用独立持久顺序 PyAV 解码器和有界前后帧。
- resolved_caption_style 已存在共享解析，但 family+bold 描述不能表示任意 weight，且 fit_single_line 会在 resolved 副本改字号；不得把该临时副本写回 authored 数据。
- 原始 basic style 预设→应用字段没有改变。最早明确的 rich recipe 变坏发生在 inspector 用旧控件重建 shadow：预设 0.5/13 变成 0.78/15；随后 graph 将 Heavy+bold=False 写成 400，snapshot 写成 500。真实 OTF name/OS2 是 Source Han Sans SC / Heavy / 900，90px 的 15 CJK advance=1350px。Qt 中该 full face 名即使 requested weight=500 仍可能匹配 Heavy，因此不能只凭数值断言已证明宋体替换。
- 新的明确字段 preset patch 不使用 inspector resolved 值，几何必须显式选择；停止样式操作暗中 split cue，测量不改 authored 字号。新增字体字段为既有 SubtitleStyle 的可选字段，不另建用户数据格式。
- 源码真实 57.55s / 1920×1080 / 60fps / 3453 帧、CQ20、p4：无字幕 11.19s、普通 ASS 12.33s、原项目静态高级阴影 40.10s，均经过完整输出解码后原子发布，AAC copy。静态高级 20 张浏览器字幕耗时 27.63s，连续合成编码 7.14s，验证 1.78s；不是 HTML/AI 动效组成绩。

## Decisions
先用用户副本证明数据与解码边界；保持 PlaybackClock 和 ClipTimeMapper 不变量。此前 active 计划继续保留各自未决项，本计划不宣称关闭它们。

## Blockers
现有副本不能复现七字自动换行；此前已询问更早失败项目/具体cue时间，未收到补充。HTML未达到一分钟，完整视频仍依赖逐帧浏览器绘制；其余未测遥测与扩展测试项列入未决验收，不冒充通过。

## Progress
- 最终c482ab2正常EXE入口三组完成：12.121/31.373/228.746秒；Build Truth548输入/536原文件/277编译模块零差异。每组3453帧完整解码、60fps、57.55s、三尾帧唯一、decoded音频SHA相同，三份各20cue保持段均有烧录像素。126项定向通过；7字根因与其余未测项保留，用户原文/时间/说话人/transform未改。
- HTML修复后冷全片221.48秒，最终300帧已直接看图确认牌体/正文可见；3453帧完整解码、尾PTS与三帧唯一、音频decoded SHA与源完全相同。7个新增真实LIVE/Remotion像素测试通过（四文本、0/59帧可见、60帧移除、960px预览单次缩放、窄框不缩字、透明层提前失败），TypeScript通过。旧高级编译测试写死无QApplication时的SimHei fallback，改为显式稳定的bundled Heavy输入后核验其900输出。
- 最终像素门推翻早前 HTML 205.11 秒“成功”的判断：四段 ProRes 的抽样 alpha 全0，最终视频字幕缺失，旧数据保留为无效视觉结果。Remotion 与 standalone 的运行时 .wt-cue 仅position:absolute而无inset，主题子项按零尺寸父容器定位到画面外；恢复舞台坐标后同帧出现完整牌体。另修复HTML预览字号重复缩放，字体准备改为等待真实加载且不自动缩字，Heavy weight贯穿appearance；增加真实LIVE/Remotion像素与透明层生产预检。正重新测试、全片计时与冻结。
- 字体缺失的完整UI门：右侧状态明确显示请求字体与临时无衬线替代，StylePreview也接入同一face/weight解析（旧控件直接QFont(未知名称)会显示宋体，与画布替代不一致）。AI legacy recipe原始字体不再被推荐字体覆盖。缺失探针redo/undo只递增appearance_generation缓存失效代数，全部作者字段保持；正常入口 warning-source-3 与完整普通生产通过，最终包将重验该提示。
- 后续像素门发现 ASS 的 90 被 libass 按 REAL_DIM（Win ascent+descent）解释，与 CSS em90 不等价。Source Han Heavy 字体表为1000/1160/288，增加仅 ASS 输出适配130.32及对应line-box基线；同15字白色字形ASS bbox(288,712,1633,797)，CSS(288,711,1633,797)，宽度一致、y差1px，项目仍90。添加真实FFmpeg字体选择/四测试文本的像素回归。3ab91f6冻结静态四范围+输出已过；完整HTML冻结首次300s验证超时并正确清掉子进程，未算成功，重建后延长审计上限并保留实耗时。
- 2026-09-11：读取治理/事实源/相关架构及预设、字体、导出入口，定位真实工程。
- 首轮里程碑：证据保存在 tmp/preset-export-20260911（before-style-diffs、style-before、decoded-pts、decode-before、ffprobe-input 及三次 benchmark JSON）。定向测试 preset/font 6、PTS 7、video graph 12、style controller 9 通过；TS 类型检查通过。扩大回归发现若干旧断言及 Qt 原生退出，逐文件诊断中。
- 第二轮：源码正常入口 headed-source 的 current/selected(2)/speaker(10)/all(20)、重复应用、几何不变、文本时间不变、保存重开、真实完整高级静态导出均通过；实际 mpv 画面 15 CJK 保持单行。旧/新 Remotion 同份 15 CJK 透明图宽 1414/1418px（含阴影），均单行，尚不能声称复现七字换行。增加仅实际 full face alias 明确证明 Heavy/900 的保守缺省身份补齐；显式 weight、自定义位置字号和缺失字体均不动。
- 旧 HTML Balatro Dealer Press 3453帧文件205.11s、完整解码通过，但后续像素门发现字幕为空，不能算有效benchmark或成功输出。保留原记录并以修复后实际可见全片重新测量。
- 616.56 驱动 / RTX5070Ti 实际 NVENC/NVDEC 可用；同质量 1080p60 普通 ASS：CPU decode+ASS 6.603s，CUDA decode→CPU ASS 6.611s；纯CUDA转码6.498s是无字幕对照，不是GPU字幕合成成绩。保留CPU解码+CPU ASS/NVENC。串行二次生产测量带资源采样：bare11.88/native11.74/静态高级29.17s；冷首轮静态40.10s同时保留。
- 取消被新预检诊断包裹成失败的回归已由测试发现并修正；生产诊断日志保留在成片旁，合成阶段独立显示；普通/高级输出均先完整解码再原子发布。压缩高级缓存增加2GiB预算与渲染器/字体字节身份。
- `test_style_recipe` 的 unsafe 直接 dict 修改后保存未抛错在48f1f31基线同样失败（隔离baseline复验），不作为本轮回归；源码测试结果不能冒充冻结结果。冻结构建与最终输出像素/音频核验继续执行。
