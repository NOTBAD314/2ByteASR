# 2026-09-10 字幕机制审计交付

**审计完成，实施未开始。** 按本轮明确选择，只进行AI字幕设计、AI断句、接话重叠及拖拽吸附审计。未改生产代码、生成新主题、打包EXE、改用户工程或配置；真实模型请求0次。入口生产HEAD为`4bb4f37d7e8f2c8e6765b4541371303d8b489ad1`。

## 已证实的主要事实

- **主题信息收窄在上游设计/prompt。** 单浅色字、单描边、无底板已存在于原回复；九项主题字段从raw到最终HTML未丢失。第四稿由Astra指定，没有真实用户选择证据。样例走临时脚本，未贯穿完整生产生成门；不能将渲染一致性当作生成机制已验证。
- **17MB主要是本地字体。** HTML的99.4137%为两份本地字体base64，模型raw仅5,493字节。本地字体/GSAP注入已经存在，不应按错误前提重做。
- **对比度零覆盖不等于通过。** 本机HyperFrames将不可交互字幕误判不可见，原装候选0；临时DOM单变量改pointer-events后候选8。未运行完整ratio测量，不能宣称对比度合格。
- **断句实际传输与界面不一致。** 历史Stage8确实是DeepSeek HTTP；Stage9四次失败来自CLI进程超时路径。离线生产路径复现了旧settings快照导致的路由分裂。Stage9已使用数字boundaries，最长失败批102字，回显全文过长不是已证实原因。
- **人工显示补偿会制造接话重叠。** 生产函数将A/B原本50ms间隔变成150ms重叠；阅读预算还可进一步扩尾。真实缓存59cue中有10对跨说话人时间重叠，不能把10对全部当作误判。
- **拖拽与吸附反馈不足。** 当前热区只在块内11逻辑px，窄cue右端会被左端抢占；hover为普通箭头，拉伸用抓手光标。吸附确实能命中B句首，却没有目标标签或专属命中状态。

## 尚未证实／证据缺失

历史Stage9具体CLI厂商/模型、PID、TTFT、每次queue wait缺失；不能把离线Grok夹具当作历史身份。10对缓存重叠哪些是真实同时说话，没有本轮听辨或独立分说话人声学证据。最初人类原话到第一版brief的逐字记录不完整，不能重建所有上游信息丢失。成功修订是Astra看图后给Grok文字反馈，没有证明Grok成功读图。

## 报告与图片

| 交付物 | 内容 |
|---|---|
| [AI_CAPTION_DESIGN_MECHANISM_AUDIT.md](AI_CAPTION_DESIGN_MECHANISM_AUDIT.md) | 两条真实链路、九问逐项、代码行号、信息在哪层丢失 |
| [VISUAL_AUDIT.md](VISUAL_AUDIT.md) | 正负参考同背景/同句/同视口，九项视觉比较与边界 |
| [AI_CAPTION_PIPELINE_V3_PROPOSAL.md](AI_CAPTION_PIPELINE_V3_PROPOSAL.md) | PreferenceDelta、丰富视觉契约、真实资产、本地编译、选择身份与独立审美硬门 |
| [ASR_SENTENCE_ROUTING_AUDIT.md](ASR_SENTENCE_ROUTING_AUDIT.md) | Stage8/9真实transport、447.95秒历史时间线、缓存/排队/两项fallback审计 |
| [SUBTITLE_OVERLAP_AND_TIMELINE_AUDIT.md](SUBTITLE_OVERLAP_AND_TIMELINE_AUDIT.md) | 重叠复现和缓存统计、热区/光标/吸附真实控件证据、改进设计 |
| [MINIMAL_IMPLEMENTATION_PLAN.md](MINIMAL_IMPLEMENTATION_PLAN.md) | 文件、函数、风险、回滚及短验收矩阵 |

图片和原始机器证据保留在仓库 `tmp/caption-audit-20260910/`。下列链接打开原图：

- [全画面A/B](../../../../tmp/caption-audit-20260910/visual/AB-full-frame.png)
- [字幕区域1:1对照](../../../../tmp/caption-audit-20260910/visual/AB-subtitle-1to1.png)
- [入场/稳定/出场关键帧](../../../../tmp/caption-audit-20260910/visual/AB-keyframes.png)
- [游戏/浅底/深底对照](../../../../tmp/caption-audit-20260910/visual/AB-three-backgrounds-1to1.png)

![同句同背景1:1字幕对照](../../../../tmp/caption-audit-20260910/visual/AB-subtitle-1to1.png)

Balatro在本机原档案也有筹码遮字、字体回退及退场残留；本轮保留这些缺陷，没有偷偷修正参考。其局部视觉层级仍明显丰富于失败稿。A的全屏CRT stage在主对照临时隐藏以保证同一背景，native版本另存，详见视觉报告。没有录可选实时动画，不声称流畅度验证。

## 唯一推荐的下一轮切片

先修 **Stage9当前配置、实际transport、日志和缓存身份一致性**，复用polished只重放一个失败批验证；不先加长timeout或猜调并发。之后再独立实施接话显示边界和时间轴手感；主题V3中先验证Balatro视觉系统可迁入新版GSAP，再做新北极熊。

本轮短验证包括生产路径离线拦截、队列预算小实验、两个fallback旧失败复现、2.37秒headed Qt夹具及真实浏览器现有主题截图。没有将失败测试改绿，没有进行完整ASR或长时播放。原theme与指定缓存哈希检查一致。技术QA、审美结论与用户认可分别记录。

IMPLEMENTATION NOT STARTED — WAITING FOR USER REVIEW
