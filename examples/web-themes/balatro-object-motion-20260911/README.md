# 纸牌、金币、显像管 · 物件动效重制

[打开三款对照预览](index.html) · [无字/有字总览](overview.png) · [独立新包](../../../dist/caption-object-motion-20260911/2ByteASR/2ByteASR.exe)

这轮直接修改真正的作者源，三稿分别构造物件、材质、文字与动作。前稿约7.5分是用户对上一版本的评价，新稿尚未经用户评分。全部视觉审核由助手直接看本地实际画面，没有上传文件。

| 方向 | 造型与动作 | 文件 |
| --- | --- | --- |
| A · 翻牌印字 | 奶油纸、酒红墨，抽牌→翻面→落墨套准→沉静→翻回牌叠 | [HTML](A/theme.html) · [主题JSON](A/theme.json) · [实际视频](A/preview.mp4) |
| B · 金币压印 | 黑铜压台、暖金币，上下模压合建立浮雕；不同层次、错时、非周期反光；松模弹币 | [HTML](B/theme.html) · [主题JSON](B/theme.json) · [实际视频](B/preview.mp4) |
| C · 显像管 | 实体橄榄壳、深绿玻璃，中心通电→分区信号锁定→扫描与干扰→压线收点余辉 | [HTML](C/theme.html) · [主题JSON](C/theme.json) · [实际视频](C/preview.mp4) |

打开新包中的 Studio，选中需要更换样式的字幕，在 AI 主题面板使用“导入档案”选择对应 `theme.json`。本轮三稿也放在新包旁的 `主题导入` 文件夹。独立 HTML 内嵌字体、GSAP 和主题，可离线打开；视频为真实 ProRes 4444 字幕导出后叠在同一游戏静帧上。原生 Studio 记录使用诊断视频，选框只属于编辑界面。

## 无字与动作证据

| 方向 | 无字装置 | 三种时长的关键帧 | 实际编码解码 | 原生 Studio |
| --- | --- | --- | --- | --- |
| A | [静帧](A/surface-game.png) · [动态HTML](A/surface.html) · [无字动作图](A/empty-motion-sheet.png) | [1.5秒](A/1500-motion-sheet.png) · [3秒](A/3000-motion-sheet.png) · [6秒](A/6000-motion-sheet.png) | [六帧](A/encoded-motion-sheet.png) | [源码](A/studio-source.mp4) · [新包](A/studio-frozen.mp4) |
| B | [静帧](B/surface-game.png) · [动态HTML](B/surface.html) · [无字动作图](B/empty-motion-sheet.png) | [1.5秒](B/1500-motion-sheet.png) · [3秒](B/3000-motion-sheet.png) · [6秒](B/6000-motion-sheet.png) | [六帧](B/encoded-motion-sheet.png) | [源码](B/studio-source.mp4) · [新包](B/studio-frozen.mp4) |
| C | [静帧](C/surface-game.png) · [动态HTML](C/surface.html) · [无字动作图](C/empty-motion-sheet.png) | [1.5秒](C/1500-motion-sheet.png) · [3秒](C/3000-motion-sheet.png) · [6秒](C/6000-motion-sheet.png) | [六帧含余辉](C/encoded-motion-sheet.png) | [源码](C/studio-source.mp4) · [新包](C/studio-frozen.mp4) |

动作图每格标明时刻。额外提供[三背景对照](background-comparison.png)、[长中文对照](long-text-comparison.png)和每稿 `detail-1to1.png`。无字检查只隐藏语义字幕，金币美元、纸牌角标等物件自身内容保留。

## 最终参数

所有时刻均相对cue起点，以下以3秒cue为例；完整逐轨参数见每稿 `timing.json`。

| 方向 | 入场 | 保持 | 出场 |
| --- | --- | --- | --- |
| A，18轨 | 0–90ms牌背折转；90–300ms纸面展平；主墨90–600ms连续线性显现，完整510ms，套色偏移≤1.6px收齐 | 600–2580ms，字内纸纤维仅4px全段慢移、纸纹透明度0.48→0.54；不反复扫光 | 2580–3000ms，翻回背面、滑回已有牌叠，仅最后6%淡出 |
| B，22轨 | 金币0–282ms旋入落定；上模240–420ms压合；浮雕252–600ms建立；接触环只有一次短亮 | 两个反光层约1762ms/1366ms，角度108°/73°、宽度1400/1100px、透明度0.46/0.22；币缘独立38°慢转；亮点各出现一次且不等间隔，无repeat/yoyo | 先松模0–168ms，金币从退场27%开始旋出；字台下沉，末段淡出 |
| C，25轨 | 点/线展开；玻璃约114–390ms展开；正文162–588ms阶梯锁定，三处小范围残影分别收齐 | 磷光通过2次、细扫描与噪点各3次；单次滚动亮带与局部短干扰，低于入退场强度 | 退场8%–64%压线，58%–64%关闭玻璃层；64%–89%收成点，余辉延续到2966.7ms实际编码帧；3000ms全透明 |

三稿主字体均为 `"Cubic 11", "Source Han Sans SC"`，1920×1080下示例正文99px，长句由原有字体测量屏障等比例缩小。B美元按实际字面校准，中心偏差横向−0.5px/纵向0px，与LUCKY实际墨迹净距13px。

| cue长度 | 入场 | 稳定阅读 | 退场 |
| --- | --- | --- | --- |
| 100ms | 20ms | 65ms | 15ms |
| 300ms | 60ms | 195ms | 45ms |
| 500ms | 100ms | 325ms | 75ms |
| 1.5秒 | 300ms | 975ms | 225ms |
| 3秒 | 600ms | 1980ms | 420ms |
| 6秒 | 600ms | 4980ms | 420ms |

短cue沿用至少65%阅读区间与每次循环至少120ms的保护，允许的重复次数随时长减少。A保持段刻意安静：1500→1873ms主字区域最大通道变化1/255，6422个像素有变化；B为15/255，C为25/255。不能用同一个“越明显越好”的阈值评价三种材质。

## 源文件与额外修复

- [author_balatro_material.py](../../../scripts/author_balatro_material.py)：三个独立作者定义，实际生成本目录HTML/JSON；共享仅字体与语义布局。
- [caption_material_direction.py](../../../twobyteasr/caption_material_direction.py)、[偏好反馈](../../../docs/design/caption-preferences.json)：把本轮物件动作、材质范围、居中和慢反光要求加入之后的新创作请求。
- [caption_creative_pipeline.py](../../../twobyteasr/caption_creative_pipeline.py)：发现并移除“每稿必须包含六种旧装饰类”的限制。source3保留主题身份、作者材质选择器、源码/实际像素验证，避免再强制纸牌带金属光、金币带CRT。
- [verify_object_caption_motion.py](../../../scripts/verify_object_caption_motion.py)、[review_balatro_material.py](../../../scripts/review_balatro_material.py)、[verify_theme_hyperframes.py](../../../scripts/verify_theme_hyperframes.py)：新增物件级实屏矩阵、真实字面差分和装饰副本标记。

**本轮没有修改共享runtime。** `renderer/src/webThemeMotion.js`、`webThemeClock.js`和`twobyteasr/theme_motion.py`与入口93d5660相同。A在现有 `min(buildMs, duration×.20)` 的600ms上限内获得510ms印墨，不需要扩展编译器。schema、HTML标记、暂停GSAP与各消费者入口保持原协议。

额外修正三个真实低对比度小字，以及C关机压缩玻璃纹理在反向seek时产生的长线残留。后者通过主题关机分层修复，没有放宽像素阈值或改引擎。最初失败证据保存在 `tmp/balatro-object-motion/production/C`，最终C证据为 `production/C-final`。指定的三个下载别名未在本次目标范围查到，使用与反馈选择器/时长匹配的仓库作者源重生成上述独立文件，没有覆盖未知下载文件。

## 验证结果与复现

从仓库根目录运行，Python为 `.venv-main/Scripts/python.exe`。配置、日志、临时工程均隔离在 `tmp/balatro-object-motion`。

```powershell
$env:QT_QPA_PLATFORM='offscreen'
$env:LOCALAPPDATA=Join-Path $PWD 'tmp/balatro-object-motion/tests/local'
$env:APPDATA=Join-Path $PWD 'tmp/balatro-object-motion/tests/roaming'
.venv-main/Scripts/python.exe -m pytest tests/test_object_caption_motion.py tests/test_caption_creative_pipeline.py tests/test_material_draft_validation.py tests/test_material_font_stack.py tests/test_theme_motion.py tests/test_web_theme_pipeline.py tests/test_build_identity.py -q

.venv-main/Scripts/python.exe scripts/author_balatro_material.py --output tmp/object-rebuild
.venv-main/Scripts/python.exe scripts/verify_object_caption_motion.py --themes examples/web-themes/balatro-object-motion-20260911 --output tmp/balatro-object-motion/object-check-final
.venv-main/Scripts/python.exe scripts/review_balatro_material.py --themes examples/web-themes/balatro-object-motion-20260911

# 对A/B/C依次执行；最终C证据使用C-final目录保留原失败。
.venv-main/Scripts/python.exe scripts/verify_motion_spec.py --theme examples/web-themes/balatro-object-motion-20260911/A/theme.json --output tmp/balatro-object-motion/production/A
.venv-main/Scripts/python.exe scripts/verify_motion_video.py tmp/balatro-object-motion/production/A --background tmp/caption-audit-20260910/visual/game.png --name A
.venv-main/Scripts/python.exe scripts/verify_theme_hyperframes.py examples/web-themes/balatro-object-motion-20260911/A/theme.json tmp/object-hyperframes/A
# 本轮使用已缓存的CLI，不触发重新下载。
& tools/node/node.exe C:/Users/12/AppData/Local/npm-cache/_npx/86748b9e441bdb73/node_modules/hyperframes/dist/cli.js check tmp/object-hyperframes/A --json --at '0.06,0.18,0.36,0.6,1.5,1.873,2.79,2.966667'

.venv-main/Scripts/python.exe scripts/verify_balatro_studio.py --themes examples/web-themes/balatro-material-20260911 --import-flow --output tmp/balatro-object-motion/studio-baseline
.venv-main/Scripts/python.exe scripts/verify_balatro_studio.py --themes examples/web-themes/balatro-object-motion-20260911 --import-flow --output tmp/balatro-object-motion/studio-source
.venv-main/Scripts/python.exe scripts/verify_balatro_studio.py --exe dist/caption-object-motion-20260911/2ByteASR/2ByteASR.exe --themes examples/web-themes/balatro-object-motion-20260911 --import-flow --output tmp/balatro-object-motion/studio-frozen
.venv-main/Scripts/python.exe scripts/verify_visible_playback.py --mode placement --theme examples/web-themes/balatro-object-motion-20260911/C/theme.json --seconds 3 --captions web
.venv-main/Scripts/python.exe scripts/verify_saved_placement_export.py tmp/visible-playback-v2/runs/20260911-165600-4x-web-none
.venv-main/Scripts/python.exe scripts/verify_studio_build_truth.py dist/caption-object-motion-20260911/2ByteASR/2ByteASR.exe --output tmp/balatro-object-motion/build/build-truth.json
& dist/caption-object-motion-20260911/2ByteASR/2ByteASR.exe --caption-provider-self-test tmp/balatro-object-motion/build/offline-selftest
```

59项回归通过（两条既有QColor弃用提示）。六时长A50/B52/C50项检查全部通过，包括双向近EOF；三稿各21项生产runtime检查、3秒90帧ProRes及六帧解码对照通过。全画布外部alpha透明，保持段阅读核心alpha255，长句单行完整且在安全区。完整HyperFrames三稿ok、0错误；B最后淡出帧有两条小字对比度warning。主字幕和微文案保留全部检查，只有明确aria-hidden装饰副本不按正文检查；美元Range盒重叠用实际字面13px间距互补。

源码与新包各三稿真实导入APPLIED、静音播放、seek通过；新包发布帧数A49/B52/C54。C拖动/撤销/保存重开14项通过；正常生产导出的字幕bbox与LIVE均为 `[167,176,799,313]`（960×540位置样本）。数据和来源见每稿验证JSON及[verification.json](verification.json)。

| 同机旧→新对照 | A | B | C |
| --- | --- | --- | --- |
| LIVE平均帧处理耗时，ms | 59.354→59.156 | 56.115→57.455 | 58.865→54.784 |
| 变化 | −0.3% | +2.4% | −6.9% |
| 约3.16s发布帧数 | 50→49 | 52→50 | 49→52 |

两轮顺序测量，期间没有其他渲染/打包负载；未见明显性能下降。这是短工程对照，不能推导所有机器和长工程性能。源数据见[performance-comparison.json](performance-comparison.json)。

新包运行提交 `99df3e1`，SourceSHA256 `6300cf30ea5491fd06dc940722bb1c7f617beae7d91a488cefe779b61aa43b6e`；536输入/524原文件/269编译模块/4字体资产核对一致，0差异。EXE SHA256 `fa02b3b91a6e21dc623f0acadbff0b58960cef1feb3df47bda656637c0f80d60`，12,241,924字节。包内离线自检13项通过、0请求。后续交付文件和文档不改变生产源码指纹；onedir包必须保留配套文件。

## 保留的问题与边界

1. Studio LIVE仍约16fps，稳定30fps尚未解决；本轮没有重写播放/抓帧系统。旧cue边界长尾问题继续保留在原活动计划。
2. 三稿是本轮修改的真实作者源。后续新AI请求已获新的约束和偏好，但没有再请求远端Provider创作，不能声称模型每次输出都达到相同质量。
3. 有界参考搜索未取得有效的金币/CRT动作视频：通用搜索服务失败或需验证码后停止。成功读取的[卡牌翻面参考](https://3dtransforms.desandro.com/card-flip)用于面/枢轴分离；[GSAP seek](https://gsap.com/docs/v3/GSAP/Timeline/seek()/)、[CSSPlugin](https://gsap.com/docs/v3/GSAP/CorePlugins/CSS/)、[SteppedEase](https://gsap.com/docs/v3/Eases/SteppedEase/)用于确定性定位与阶梯行为。金币/CRT的具体动作由本轮独立设计推导，未冒称观察过缺失的参考。
4. 审美是否达到你的高级主题标准仍由你判断；这里的通过表示实屏、导入、时序、字体和编码证据成立。
