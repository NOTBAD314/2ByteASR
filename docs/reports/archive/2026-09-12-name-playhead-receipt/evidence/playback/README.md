# 播放长尾证据（2026-09-12）

**严格性能验收未通过。** 实际项目矩阵与连续 1000 段覆盖均有独立源码/最终包运行证据；覆盖通过不等于长尾达标。全部失败保留在 [metrics.json](metrics.json)，早期变化源码的探索不能当成同源码因果对照。

最终包身份为 `96830567982ed376084eb1b72803016e38af4412`，SourceSHA `be435c60a9d3b5ae9c7c637956629c71bc21a271e02a3ef61d58bba21c483bdd`，运行中 `packaged=true`，570 个源输入。源码实际六组是在静态重复分层守卫之前的 `fd17254` / SourceSHA `d47f7c32bf0bbcdd2e8af50e3bc7718a992ddcee8ff89add83a211a07802283d`；因此不可把跨 runtime、跨探针的两张表直接当作单变量优化百分比。

数值单位均为毫秒。边界窗口为 cue 起止附近 ±33.4ms 与跨越该边界的间隔；“全程 max”包含普通区间最大值。绘制间隔按 project_ms 真正移动记录，同一像素仍计入，不靠丢弃同像素更新改善指标。严格门为边界 P99≤20、全程 max≤33.4、GUI 心跳 max≤50、边界 P95−普通 P95≤4。完整普通区间分布、样本数、尺寸、CPU、GC 与有效渲染路由在 JSON；线程 CPU 的 Windows 计数精度不能单独证明 native wait 或 GIL 所有权。

## 实际项目：源码六组

原始只读工程包含 20 条 cue、一个实际字幕轨，媒体57.55秒/60fps。双轨样本明确逐条深拷贝到第二 speaker，保留每条正文与时间，两个真实轨共40条；不是仅传 `--tracks 2`。配方也逐条审计：native 无高级配方，static 使用原嵌入 remotion visualGraph，HTML 使用完整 Balatro 对象运动主题。

| 样本 | 轨/cue | DPR | 列表/工具 | 选中 | 探针 | 边界P95 | 边界P99 | 全程max | 心跳max | P95差 | 严格门 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| source-actual-html-1 | 1/20 | 2.0000 | 隐/显 | 否 | light | 27.2614 | 95.1231 | 118.7914 | 79.8577 | 4.4054 | 未通过 |
| source-actual-html-2 | 2/40 | 1.5000 | 显/显 | 是 | light | 32.0364 | 60.0110 | 66.3656 | 40.3268 | 11.2557 | 未通过 |
| source-actual-native-1 | 1/20 | 1.2500 | 隐/隐 | 否 | light | 19.6756 | 26.8838 | 30.1177 | 18.9206 | 2.5649 | 未通过 |
| source-actual-native-2 | 2/40 | 2.0000 | 显/显 | 是 | light | 19.7751 | 26.5475 | 31.4618 | 18.7715 | 2.5318 | 未通过 |
| source-actual-static-1 | 1/20 | 1.5000 | 显/隐 | 是 | light | 133.6866 | 202.2806 | 211.4772 | 198.9052 | 111.2491 | 未通过 |
| source-actual-static-2 | 2/40 | 1.2500 | 隐/显 | 否 | light | 118.4028 | 162.4939 | 167.2419 | 146.7119 | 96.0941 | 未通过 |

## 实际项目：最终完整 onedir 六组

| 样本 | 轨/cue | DPR | 列表/工具 | 选中 | 探针 | 边界P95 | 边界P99 | 全程max | 心跳max | P95差 | 严格门 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| package-actual-html-1 | 1/20 | 2.0000 | 隐/显 | 否 | light | 29.3101 | 90.8142 | 116.7459 | 78.6065 | 8.4421 | 未通过 |
| package-actual-html-2 | 2/40 | 1.5000 | 显/显 | 是 | light | 31.6789 | 57.3245 | 99.2466 | 87.6894 | 13.4149 | 未通过 |
| package-actual-native-1 | 1/20 | 1.2500 | 隐/隐 | 否 | light | 18.5061 | 20.9364 | 30.1638 | 18.9073 | 1.2991 | 未通过 |
| package-actual-native-2 | 2/40 | 2.0000 | 显/显 | 是 | light | 20.7877 | 26.0192 | 27.4676 | 26.3756 | 3.7668 | 未通过 |
| package-actual-static-1 | 1/20 | 1.5000 | 显/隐 | 是 | detailed | 65.1478 | 92.2246 | 167.5535 | 97.9135 | 46.0560 | 未通过 |
| package-actual-static-2 | 2/40 | 1.2500 | 隐/显 | 否 | light | 63.4480 | 80.0679 | 96.7762 | 68.7764 | 45.3129 | 未通过 |

上述12组均核实实际DPR、实际轨数、选中模型状态、列表和工具整块显隐，并实际经过所有20/40条 cue。包 static1 使用 detailed，源码六组的 static1 为 light；同详细探针静态前后专项列在下方。包 static1 的边界 max 为103.3099，但普通区间出现167.5535，因此保留167.5535为全程最大，不只报告较好的边界值。

## 连续1000段与新AI夹具

1000段每段225ms、首段250ms开始；从1225条唯一语料中按顺序取前1000条，每轨一次，不循环少数句子凑数量。双轨共2000条均实际经过1001个边界时间。该语料是合成压力文本，不声称与视频语义相符。测试媒体由原60fps视频作 stream-copy 重复得到227.456秒，连接时间戳使容器平均帧率为59.99419666；未降帧或重新编码。唯一Clock保持1×，既有visual/flush timer均16ms，视口30秒并跟随。

| 样本 | 轨/cue | DPR | 列表/工具 | 选中 | 探针 | 边界P95 | 边界P99 | 全程max | 心跳max | P95差 | 严格门 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| source-1000-html-complete | 2/2000 | 1.5000 | 显/显 | 是 | light | 32.3487 | 43.1266 | 63.3237 | 43.2633 | 11.6187 | 未通过 |
| package-1000-html-detailed | 2/2000 | 1.5000 | 显/显 | 是 | detailed | 31.7548 | 39.4816 | 108.7807 | 86.1220 | 11.9084 | 未通过 |
| package-1000-html-light-control | 2/2000 | 1.5000 | 显/显 | 是 | light | 32.6185 | 41.8800 | 76.3407 | 59.5069 | 12.2664 | 未通过 |
| package-new-ai-32 | 2/64 | 1.5000 | 显/显 | 是 | light | 25.8452 | 28.2359 | 37.0947 | 36.6563 | 6.0847 | 未通过 |

| 长测 | 连续秒数 | 最后Clock位置ms | 末cue结束ms | 实际cue数 | 普通P95 | 私有内存增长bytes | 播放中恢复GC |
|---|---|---|---|---|---|---|---|
| source-1000-html-complete | 225.3657 | 225270 | 225250 | 2000 | 20.7300 | 71270400 | 否 |
| package-1000-html-detailed | 225.3069 | 225278 | 225250 | 2000 | 19.8464 | 135507968 | 是 |
| package-1000-html-light-control | 225.3070 | 225256 | 225250 | 2000 | 20.3521 | 70782976 | 否 |

Source1000是 light，遗漏Qt/native/watchdog/worker细节已明确列出，不能拿别次短测补成它的根因。包 detailed 与 light-control 是同最终包、同夹具、同DPR的独立运行；详细探针使用有界内存且播放时不写盘，仍有CPU与内存开销。128MiB是每秒检查的策略恢复触发值，不是硬内存上限；最终detailed因135,507,968bytes增长恢复正常GC，恢复后的长尾也保留。

同包light对照只增长70,782,976bytes，播放期间没有恢复正常Gen2策略，但仍四门全部失败。这个独立控制支持“详细探针会影响内存/GC恢复时机”，也表明它不能解释全部长尾；两次运行不是完全相同的系统调度轨迹，不从单次样本推算稳定优化百分比。

新AI32使用最终包普通AI生成的原样A稿：技术契约通过，实际15帧视觉审核被拒绝。夹具文件SHA256 `e47a3cabb99e9661ace1fb705608eb71efd5f4688f1dd4d320a08ee25280cca4`。它只作为真实新主题性能条件；没有选择、应用、保存、重开成功的声明。实际截图也保留其左上偏置等视觉问题。

## 同次最差完整时序

下列文件保留对应运行全部已保存的最差窗口事件，包含前后50ms上下文；每个事件的 relative_ms 相对该间隔首帧。绝不跨运行拼接。原始events.gz不复制进归档，保留在workspace tmp，路径、大小和SHA256见 [raw-manifest.json](raw-manifest.json)。

- [源码静态改前](source-static1-detailed-worst.json)：全程222.6347ms。同窗静态GUI提交64.096ms，同时advanced-live-render与advanced-live-layers重复软边/描边准备；“全程最大提交100.5129ms”不是该最差窗提交值，不能混写。
- [源码静态改后](source-static1-after-worst.json)：全程198.9568ms。重复提交已减少，首次软边/描边准备相关长尾仍存在。
- [最终包静态](package-actual-static-1-worst.json)：全程167.5535ms，media10920→11082；503事件，同窗有advanced_live_layers软边/描边准备、GUI fidelity geometry与publish。Python栈不足以闭合原生锁归因。
- [源码1000 light](source-1000-html-complete-worst.json)：全程63.3237ms，缺失的详细层保持缺失。
- [最终包1000 detailed](package-1000-html-detailed-worst.json)：全程108.7807ms，media70187→70280，480事件。+13.7094→75.3563ms发生Gen2回收61.6469ms；它位于apply74.5401ms/compositor73.7242ms跨度内。watchdog看到audio_graph的生成式是GC触发位置，不证明音频签名计算本身耗时61ms。+107.2435ms收到appRoot paint，+108.7807ms播放头再次绘制。
- [最终包1000 light对照](package-1000-html-light-control-worst.json)：同包同夹具独立轻探针最差窗口；缺失Qt/native/watchdog层不由详细样本补写。

静态最小优化只跳过“无tracks且无effect_layers”的冗余第二次分层，完整文字/描边/阴影/材质保留。GLITCH/RGB_SPLIT即使无显式tracks仍有后处理，继续走原pipeline。可见旧settled图与直接完整图在DPR1.25/1.5/2.0的最大RGBA差为2/2/1（满量程255），均值约0.0026；这与分层alpha取整差一致，但精确机制尚未单独证明，**不是逐字节相同**。真实动画Fidelity接管后恢复播放仍经过专门测试。

静态源码详细探针专项保持实际原工程单轨20cue、DPR1.5、列表显/工具隐、选中、同详细探针。源码提交与相关包装审计身份见metrics；下表只报告观测变化。

| 静态详细样本 | 边界P95 | 边界P99 | 全程max | 心跳max | P95差 | GUI static commit 全程max | rescale 全程max |
|---|---|---|---|---|---|---|---|
| source-static1-detailed（守卫前） | 144.6907 | 209.5730 | 222.6347 | 187.1501 | 122.3213 | 100.5129 | 80.3346 |
| source-static1-after（守卫后） | 121.1075 | 173.6314 | 198.9568 | 110.4569 | 102.1362 | 5.5475 | 1.4998 |

两组仍四项严格门失败。最小守卫解决了冗余准备/提交，首次高级光栅准备以及其他异步高保真层发布的争用仍需后续处理。

## 固定源码单模块消融（source runtime，基线+7开关共8组）

以下8组均使用source runtime，共享最终SourceSHA be435c60…、light、32段双轨、DPR1.5、列表/工具全显、选中状态。none为基线，其余7组每次只关闭表中一个模块，所有64条cue实际经过。单模块关闭均未消除严格长尾，失败值不筛掉。

| 样本 | 边界P95 | 边界P99 | 全程max | 心跳max | P95差 | 严格门 |
| --- | --- | --- | --- | --- | --- | --- |
| final-module-autoscroll | 30.9130 | 40.5777 | 43.1168 | 29.3152 | 10.4490 | 未通过 |
| final-module-html | 29.1242 | 40.0986 | 44.3604 | 28.1773 | 10.9542 | 未通过 |
| final-module-inspector | 31.4494 | 41.1247 | 44.9760 | 37.4637 | 10.1975 | 未通过 |
| final-module-list-highlight | 29.8808 | 32.5537 | 40.4991 | 42.9043 | 10.6532 | 未通过 |
| final-module-none | 30.1036 | 34.6944 | 42.0046 | 26.8548 | 11.1329 | 未通过 |
| final-module-overlay | 29.9615 | 41.0142 | 96.9977 | 86.0178 | 11.5662 | 未通过 |
| final-module-snap | 30.5035 | 33.5864 | 40.4351 | 28.3537 | 10.1329 | 未通过 |
| final-module-waveform | 31.7116 | 42.6508 | 55.8669 | 44.0127 | 11.8376 | 未通过 |

HTML开关停止LIVE浏览器发布链，但后续caption准备仍可能构造HTML配置；不能把该开关描述为所有HTML相关计算全部关闭。列表高亮、自动滚动、inspector、overlay、waveform和snap均为独立开关。更早的10组有6个不同SourceSHA，只作为探索保留。

另外6组 frozen-key 控制共享 SourceSHA 0a810dc2… 和实际DPR1.5，比较GC策略、Clock elapsed源、背景opaque、同消费者8ms与light探针。结果均未过严格门；8ms让主进程单核CPU约61.5%→89.0%，故未进生产。GC压力专项实际DPR0.857，独立保留为功能恢复证据，不与1.5性能组做因果比较。完整数值均在metrics.json。

## 实际字幕画面与限制

所有截图均在测量停止后，暂停seek至cue中段，使用mpv原生截图。它们显示实际视频和字幕配方，不用Qt抓图的黑色native视频区域替代。这里的capture gate只验证PlaybackClock意图/presentation和图像产出；**不验证实际解码视频PTS**，后者另有失败门禁。部分空选中模型状态在暂停后仍显示已有橙色变换手柄，这些图不能作为“未选中手柄正确隐藏”的证据。

| Runtime/配方 | 原生图 |
|---|---|
| source native | [source-actual-native-1.png](source-actual-native-1.png) |
| source static（优化后） | [source-static1-after.png](source-static1-after.png) |
| source HTML | [source-actual-html-1.png](source-actual-html-1.png) |
| final native | [package-actual-native-1.png](package-actual-native-1.png) |
| final static | [package-actual-static-1.png](package-actual-static-1.png) |
| final HTML | [package-actual-html-1.png](package-actual-html-1.png) |
| final 新AI，视觉已拒绝 | [package-new-ai-32.png](package-new-ai-32.png) |
| final 1000，第501句 | [package-1000-html-detailed.png](package-1000-html-detailed.png) |

审计始终使用用户项目、媒体的只读输入与独立tmp副本。raw路径在安全归档中改为workspace标签，不保留无关原始cue正文或用户绝对路径。

## 再次复验

从仓库根运行；每次使用新的output目录，工具拒绝覆盖既有结果。全长严格门不通过时退出码1是被保留的验收结果，不等于未产生结果。实际DPR会在测试开始前核对，无法达到请求值则停止测量，不以环境变量名替代实测。

```powershell
& .venv-main/Scripts/python.exe scripts/verify_playback_tail.py --exe dist/name-playhead-receipt-20260912-r1/2ByteASR/2ByteASR.exe --output tmp/playback-recheck-1000-detailed --count 1000 --project tmp/preset-export-20260911/source/project.2byteproj --cue-corpus tmp/long-project/20260909-101535/fixture.2byteproj --caption html --tracks 2 --dpi 1.5 --panels both --selected 1 --probe detailed --window-seconds 30
```

完整widget paint探针在启动前设 `$env:TWOBYTEASR_TAIL_WIDGET_PAINT='1'`。轻探针对照改为 `--probe light` 且换独立output目录。实际项目矩阵加 `--actual` 并使用上表对应 caption/tracks/dpi/panels/selected；不传cue-corpus。新AI32使用 `--count 32 --theme tmp/name-playhead-receipt-20260912/ai-performance-fixtures/final-exe-visual-rejected-A/theme.json`，仍须保留其visual_rejected状态。
