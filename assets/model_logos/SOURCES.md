# 模型图标与扩展组件图标

核对范围为 model_workshop.MODELS 的全部条目和 optional_components.COMPONENT_IDS 的 3 个条目。下列文件名均相对 assets/model_logos。应用运行时只读本地文件或随 QtAwesome 安装的字体，不会请求下列地址。

## 新增图标

| 模型 | 本地文件 | 官方来源和许可 |
| --- | --- | --- |
| mfa_aligner | mfa.svg | [Montreal Forced Aligner 文档图标](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner/blob/main/docs/source/_static/logo.svg)，[文档指定为 html_logo](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner/blob/main/docs/source/conf.py)。原样保留。[项目 MIT 许可证](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner/blob/main/LICENSE)一并保存在 [mfa-LICENSE.txt](mfa-LICENSE.txt)。仅用于识别该项目。 |
| cohere_transcribe、cohere_transcribe_nano | cohere.png | [Cohere 的 GitHub 组织](https://github.com/cohere-ai)头像（GitHub 已验证该组织），[原图](https://avatars.githubusercontent.com/u/54850923?s=460&v=4)。 |
| haas_ja | third-intelligence.png | 模型作者 Third Intelligence 的 [GitHub 组织](https://github.com/third-intelligence)头像，与其 [Hugging Face 组织](https://huggingface.co/third-intelligence)的相同，[原图](https://avatars.githubusercontent.com/u/205316339?s=460&v=4)。 |
| spark_asr_v2 | iflytek-spark.png | 讯飞星火的 [App Store 图标](https://apps.apple.com/cn/search?term=%E8%AE%AF%E9%A3%9E%E6%98%9F%E7%81%AB)，与[讯飞星火网站](https://xinghuo.xfyun.cn/)的图标是同一个标志。 |
| mai_latest | microsoft.png | [Microsoft 的 GitHub 组织](https://github.com/microsoft)头像，[原图](https://avatars.githubusercontent.com/u/6154722?s=460&v=4)。 |
| seed_standard | byteplus.png | [BytePlus 的 GitHub 组织](https://github.com/byteplus-sdk)头像（组织资料写着官网 byteplus.com），[原图](https://avatars.githubusercontent.com/u/86451563?s=460&v=4)。 |
| fun_flash | alibaba-cloud.png | 提供这个接口的阿里云，[GitHub 组织](https://github.com/aliyun)头像（GitHub 已验证该组织），[原图](https://avatars.githubusercontent.com/u/941070?s=460&v=4)。 |
| scribe_v3 | elevenlabs.png | [ElevenLabs 的 GitHub 组织](https://github.com/elevenlabs)头像（GitHub 已验证该组织），[原图](https://avatars.githubusercontent.com/u/94471909?s=460&v=4)。 |

mfa.svg 的 SHA-256 为 3bc217ef065410bd2cb02bef1e58e95ca52927007edae8255c054d790305023a。

cohere、third-intelligence、iflytek-spark、microsoft 在 2026-12-21 下载，byteplus、alibaba-cloud、elevenlabs 在 2027-01-01 下载（用户要求给没有图标的模型补官方或公司图标）。只裁掉四周空白、缩到 256 像素以内，图形和颜色没有改动。它们是各公司的商标，这里只用来指明模型是谁做的；各公司没有为本应用单独授权，收到异议时把对应条目的 `logo_asset` 去掉，就会退回字形。

| 文件 | SHA-256 | 下载原图的 SHA-256 |
| --- | --- | --- |
| cohere.png | 00d3c0c713797360bdc11f155571b4881481ade0bbddf19a3d3ebdfb91c45e12 | 480fa5fa6317f1220926dd20e30c5d8eae61b4bdd503d312180c648983a55eb5 |
| iflytek-spark.png | 50ef4d9d779d7241e6f65c2093f002aac1505ba91a64e3f43de34388687d3a30 | a12f37e0016d93635087b9811e2ebe626e0c47f97bc2170fe120c6744c2aa675 |
| microsoft.png | ff68f1bf5f7f91de98cc9ff5a660d285e19db713d80749378088a07597940f52 | 45b898f579d3e610f40533bf9183524bbe82c93460b37842d7fe851b55219328 |
| alibaba-cloud.png | ba220e3660a8fe221cb18b64cb8fe3e76547950357faddfd8233728b69f1596b | 1d98d390c1ead7a6ba7945f236ea43886c13b977e08d82aacdfa623940218b8a |
| byteplus.png | 74bc482842270dd4d4d1ad108fe6b312b083a4a64fdac7095e0929b6c4581aba | 2e7c4f6811a28a985f96ab0c5a0e3d660d97acb011dae8e5ea976c5b4fcf62c8 |
| elevenlabs.png | 9e343fd2499c7586d83b31e0964586cdd8134e4d8dc857758d452a955ecc4914 | 53d06b745f629bbfca9db24bbea7cdaf50daabc4d10089a0b62ed423565a2f8d |
| third-intelligence.png | e5a3e6c2dbf5fbd61d08a4f5131890b93c9d36f62e4b9f35a133ff082b138260 | 7bb11fb100e9284f4deeebff850a87dc2d59597a4a274548273c0e1cfbcfe770 |

## 未引入新品牌素材的条目

图形由 twobyteasr/local_models/model_icons.py 读取 QtAwesome 字体，fa5s 和 fa5b 属于 [Font Awesome Free](https://fontawesome.com/license/free)，mdi6 属于 [Material Design Icons](https://github.com/Templarian/MaterialDesign-Webfont/blob/master/LICENSE)。字体许可与商标使用权分开看。

| 条目 | 字形 | 核对结果 |
| --- | --- | --- |
| custom_asr_api | fa5s.code | 可连接任意服务商，改用协议图形，去掉 OpenAI 图片。 |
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
