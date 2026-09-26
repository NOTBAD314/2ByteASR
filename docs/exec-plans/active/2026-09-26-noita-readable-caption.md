# Noita 可读字幕与可编辑代理预览

## Goal
根据官方实机/UI/炼金和法术参考，设计多方向草案并把原创 Noita 气质字幕接入现有组件、AI、HTML/MotionSpec、Studio 和导出，兼顾可读性与播放性能。

## Non-goals
不复制官方资源为主题资产；不改 ASR、工程/设置 schema、用户数据和已采用主题；不另建引擎。现存脏工作保留。外部模型新调用与本地作者实现明确分列。

## Acceptance criteria
- 记录真实参考、结构化风格分析及四方向取舍；正式稿具炼金/洞穴秘术特点而非通用像素框。
- 实心中文主字、稳定阅读底板，复杂/深浅背景、长短/混排/换句均可读。
- 150–450ms主题入场、局部低频持续、干净回收退场；无全行抖动/中心扩展。
- 现有 AI 源码/组件生成路由可用；HTML 与 MotionSpec 原样保留，可编辑、归档重开、生产导出。
- 草稿/标准/完整三级可选；采用后透明帧代理可生成、复用、失效并优先播放，编辑后退回 HTML。
- 顺逆 seek、连续6秒和1.5秒、清场、代理/源图一致；记录更新间隔高分位和最坏值。
- 实际 Studio 采用、改字、保存重开、导出验证；未验范围明确。

## Current state
研究与源码定位中。前一冰v7有12个携字片组/55轨，既有性能记录960×540暖帧中位76.17ms、UI约9.9更新/秒，capture占主要成本；不是本轮测量。初始Git差异保存在tmp/noita-20260926/baseline/preexisting.patch。

## Tasks
- [x] 参考研究、四方向与源码诊断。
- [x] 原创版本化组件、AI指导/来源接入。
- [x] 三级预览与透明代理缓存基础链路（代码及定向测试，真实UI待验）。
- [ ] 生产像素/动画/性能/Studio/导出验证。
- [ ] 状态/架构/交付文档及增量提交。

## Verification strategy
复用RendererService、真实GSAP与普通Studio入口；所有验证写tmp并先设TWOBYTEASR_TEST_ROOT。性能区分取帧耗时、缓存命中和实际更新，不用成片帧率代替LIVE。相关回归分文件运行；先完成低风险本地链路再评估新模型调用必要性。

## Findings
- agent-reach Exa未配置；web工具404。浏览器Google搜索、Noita官网和wiki.gg正常，已见官方Holy Mountain截图中的暗石、金色刻符、局部蓝/绿法光与细小法杖。
- HyperFrames非当前生产引擎；主链为源码工件→cueHtml/cueCss/MotionSpec→现有GSAP/RendererService。

## Decisions
选reaction炼金反应铭牌：小药瓶/刻符与不规则暗石承托，比tablet轻、scroll更适合常规长句、warning适用范围更广。四草案均为可导入原始HTML/MotionSpec。保留冰作品为标明身份的失败对照，不视为满意基线。

代理使用30fps透明PNG序列，后台独立RendererService、最多8排队/15秒cue/512MiB盘预算/32MiB读帧内存，完整manifest原子发布。默认仅已验证Noita纯cue组件在Studio已采用路径自动生成；候选审查不触发代理。未完成/损坏/超预算回退HTML；暂停精确帧仍用HTML，播放读取代理。缓存身份含源码/字体HTML/运行时/文案/说话人/时长/位置/尺寸/质量，不进入工程schema。

## Blockers
暂无本地实现阻塞。agy按当前认证结果决定读图回退。

## Progress
- 2026-09-26：读需求、规则、最新冰计划和现有架构，开始联网参考与实时/缓存路径审计。
- 2026-09-26：官方截图013/010与wiki.gg法杖说明图已实际查看；四方向在现有RendererService出图，v8单套实心字、21轨、无SVG滤镜。960×540暖取帧首轮中位60.65ms/p95 64.64ms/max69.31ms，仍需代理。反向seek最多29个边缘像素差1色阶，首尾alpha为空；不签严格相同。
- 2026-09-26：接入Noita词路由、随包指导/哈希、v8组件源码协议、Noita专属联网参考与动作提示；Noita优先于用户反例中出现的“冰”，防止错误路由回冰或CRT。23项定向测试通过。agy认证要求重新登录，未重试，回退助手直接读图。
