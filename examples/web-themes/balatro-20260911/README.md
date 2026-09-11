# Balatro 三份候选

当前助手实际看图审核后提供，用户尚未选择/评分；未应用正式工程。每段3秒静音。

[打开三稿预览](index.html)

原始用户要求SHA256：`34a8040937bab67ada5587d110fc95f205373bdc0990a77d8baa1c79e1fbf993`。完整原文在raw-user-prompt.txt，逐阶段账本在ledger.json。

| 方向 | 主题服从 | 色彩 | 材质 | 构图 | 字体 |
|---|---:|---:|---:|---:|---:|
| A 抽卡锁轨 | 8.2 | 8.0 | 7.8 | 8.2 | 8.2 |
| B 红蓝结算 | 8.8 | 8.6 | 7.8 | 8.8 | 8.6 |
| C 稀有压印 | 8.2 | 8.0 | 8.0 | 8.4 | 8.1 |

以上为当前助手对实际像素的主观评价，不是自动得分、Provider排行榜或用户认可。

## A · 抽卡锁轨

牌组抽出 → 滑轨锁定 → 反向收纳

[3秒动画](A/preview.mp4) · [HTML](A/theme.html) · [导入JSON](A/theme.json) · [Remotion](A/Remotion.tsx) · [HyperFrames](A/hyperframes/index.html) · [ColorRole/MaterialContract/MotionContract](A/contracts.json)

![游戏1920×1080](A/hero-game.png)

![1:1关键帧](A/keyframes-1to1.png)

[1:1独立细节](A/detail-1to1.png) · [正面参考同屏对照](A/positive-comparison.png) · [Studio原生实录](A/studio-preview.mp4)

竖置红蓝牌组、J与方块牌角、滑轨齿和侧爪、蓝筹码乘红倍率；纸纤维与压铸边缘可见。横牌仍偏宽，排印JOKER没有角色插画。

## B · 红蓝结算

蓝筹码落定 → 红倍率入位 → 结算回收

[3秒动画](B/preview.mp4) · [HTML](B/theme.html) · [导入JSON](B/theme.json) · [Remotion](B/Remotion.tsx) · [HyperFrames](B/hyperframes/index.html) · [ColorRole/MaterialContract/MotionContract](B/contracts.json)

![游戏1920×1080](B/hero-game.png)

![1:1关键帧](B/keyframes-1to1.png)

[1:1独立细节](B/detail-1to1.png) · [正面参考同屏对照](B/positive-comparison.png) · [Studio原生实录](B/studio-preview.mp4)

字幕上层接入CHIPS120×MULT4=480，蓝筹码与红倍率分区明确；火焰限制在红色模块；入场依次结算。材质更像印刷计分屏，非真实旧CRT像素复刻。

## C · 稀有压印

卡面入台 → 角度与局部foil联动 → 松爪回收

[3秒动画](C/preview.mp4) · [HTML](C/theme.html) · [导入JSON](C/theme.json) · [Remotion](C/Remotion.tsx) · [HyperFrames](C/hyperframes/index.html) · [ColorRole/MaterialContract/MotionContract](C/contracts.json)

![游戏1920×1080](C/hero-game.png)

![1:1关键帧](C/keyframes-1to1.png)

[1:1独立细节](C/detail-1to1.png) · [正面参考同屏对照](C/positive-comparison.png) · [Studio原生实录](C/studio-preview.mp4)

四角压台开放、游戏透出、JOKER副牌、上下局部彩色衍射带；牌面角度与foil同一有限阶段联动。色彩较克制，未作全屏闪光。

## 验证边界

三稿均经共享暂停GSAP时间轴、100/300/500ms短cue、长中文、六个Remotion生产帧、3秒ProRes4444真实编码和六帧解码比较。完整视频比较均通过（阈值可见像素MAE<3，实测最大<0.50）。唯一冻结包22f1787的Studio正常入口原生WGC截图及各3.16秒静音录屏通过；LIVE帧生成约61ms/帧，不冒充30fps。

HyperFrames lint/runtime/61动作采样通过；通用layout检查将复制描边层、透明梯度字芯及计分/牌角重叠标为遮挡或未绘制。原始hyperframes-check.json保留错误，完整check未通过。实际像素与文字完整性另行核验，未伪造绿灯。

ColorRole 60/23/12/5是创作面积目标，support与shadow归入base；未声称像素面积精确达标。图像生成端点一次404，因此仅用清楚的JOKER排印标记。Agy图片外发被自动审批拒绝，未执行；Astra直接看过真实图。Grok/DeepSeek/CodexCLI本轮没有主设计请求。

历史theme(2).html未定位，未用近名文件代替；已核验旧版Balatro CRT Mult来源。工程未自动应用；未来新生成若无实际看图审核记录，将停在VISUAL_REVIEW，当前尚无自动授权视觉服务闭环。

Remotion.tsx是共享生产组件的薄入口，逐帧时间由useCurrentFrame()和interpolate驱动；真实视频由renderer/src/index.ts的SubtitleOverlay与export-props.json导出。HTML和HyperFrames使用相同作者DOM/CSS/MotionSpec，不另画一个简化版。
三个Remotion薄入口已分别实际编译并渲染第45帧，与审核英雄帧的可见像素MAE为0.05265/0.02943/0.08379。运行时需将renderer/public设为publicDir以读取现有字体；首次缺少publicDir的字体404结果不作为通过证据。该独立检查首次自动下载了Remotion所用的Chrome Headless Shell，随后使用本地浏览器。见[入口验证](verification/remotion-entries.json)。

[冻结身份与源码核对](verification/build-truth.json) · [冻结Studio原始状态](verification/studio-frozen.json) · [cue边界完整统计与慢边界调用链](verification/cue-boundary.json) · [本轮九项交付记录](../../../docs/exec-plans/active/2026-09-11-cue-boundary-balatro.md)
