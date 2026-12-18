# 模型图标与扩展组件图标

核对范围为 model_workshop.MODELS 的 27 个条目和 optional_components.COMPONENT_IDS 的 3 个条目。下列文件名均相对 assets/model_logos。应用运行时只读本地文件或随 QtAwesome 安装的字体，不会请求下列地址。

## 新增图标

| 模型 | 本地文件 | 官方来源和许可 |
| --- | --- | --- |
| mfa_aligner | mfa.svg | [Montreal Forced Aligner 文档图标](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner/blob/main/docs/source/_static/logo.svg)，[文档指定为 html_logo](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner/blob/main/docs/source/conf.py)。原样保留。[项目 MIT 许可证](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner/blob/main/LICENSE)一并保存在 [mfa-LICENSE.txt](mfa-LICENSE.txt)。仅用于识别该项目。 |

mfa.svg 的 SHA-256 为 3bc217ef065410bd2cb02bef1e58e95ca52927007edae8255c054d790305023a。

## 未引入新品牌素材的条目

图形由 twobyteasr/local_models/model_icons.py 读取 QtAwesome 字体，fa5s 和 fa5b 属于 [Font Awesome Free](https://fontawesome.com/license/free)，mdi6 属于 [Material Design Icons](https://github.com/Templarian/MaterialDesign-Webfont/blob/master/LICENSE)。字体许可与商标使用权分开看。

| 条目 | 字形 | 核对结果 |
| --- | --- | --- |
| haas_ja | fa5s.language | [原模型](https://huggingface.co/third-intelligence/Haas-ja-v1.0)和 [GGUF](https://huggingface.co/cstr/Haas-ja-v1.0-GGUF) 未查到可单独分发的模型图标。 |
| cohere_transcribe、cohere_transcribe_nano | fa5s.microphone | [Cohere 新闻资料](https://cohere.com/newsroom)有媒体包，未确认可随本应用分发。 |
| spark_asr_v2 | mdi6.creation | [讯飞平台协议](https://www.xfyun.cn/doc/policy/agreement.html)涉及标识使用限制，保留原有星形图形。 |
| custom_asr_api | fa5s.code | 可连接任意服务商，改用协议图形，去掉 OpenAI 图片。 |
| mai_latest | fa5b.microsoft | 沿用既有字体字形，未下载新标识。[微软品牌指引](https://www.microsoft.com/en-us/legal/intellectualproperty/trademarks)，原字形的品牌许可未复核。 |
| puppet-core-pack、puppet-ai-decompose、puppet-ai-autorig | fa5s.cube、fa5s.layer-group、fa5s.project-diagram | 应用自有的扩展组件，分别表示核心包、拆层和绑定。 |

## 既有本地图片

这些 PNG 在仓库初始提交 00eeb1f7d 中已经存在。链接用来说明其对应项目，原始图像下载地址与再分发授权尚未核实，不能作为新的授权凭据。

| 条目 | 文件 | 项目 |
| --- | --- | --- |
| moss、mosi_moss_pro | openmoss.png | [OpenMOSS](https://github.com/OpenMOSS) |
| firered、firered_llm | firered.png | [FireRedTeam](https://github.com/FireRedTeam) |
| qwen_cloud_filetrans、qwen31_filetrans、qwen_local、qwen_aligner、mlx_qwen3_asr_0_6b、mlx_qwen3_asr_1_7b、mlx_qwen_aligner | qwen.png | [Qwen](https://github.com/QwenLM) |
| glm_asr_nano | zai.png | [Z.ai](https://z.ai/) |
| canary_qwen | nvidia.png | [NVIDIA](https://huggingface.co/nvidia/canary-qwen-2.5b) |
| omni_asr_llm_7b | meta.png | [Meta](https://github.com/facebookresearch/omnilingual-asr) |
| groq_api | groq.png | [Groq](https://groq.com/) |
| openai_api、whisper | openai.png | [OpenAI](https://github.com/openai/whisper) |
| sensevoice、paraformer、funasr_nano | modelscope.png | [ModelScope](https://www.modelscope.cn/)、[FunASR](https://github.com/modelscope/FunASR) |
