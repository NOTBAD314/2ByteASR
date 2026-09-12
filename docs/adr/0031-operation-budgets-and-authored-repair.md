# 0031 — 操作输入预算与作者源码最小修复

状态：Implemented，2026-09-12；正常AI三稿与冻结验收另记活动计划。

df50在首次三稿生成、模型启动前失败：图片和prompt作为Windows参数，再重复携带schema，实际转义后44,358个UTF16单位。扩大上限或牺牲到256×144都不能解决传输边界。

采用generate、regenerate_candidate、local_patch、numeric_patch、visual_feedback五类预算；另保留普通调用的general预算。输入字节、保守文本/图像token估算、输出预留、总上下文、图数/尺寸分别检查；ProviderService在任何可能的健康探测前检查，适配器直接调用入口再检查。超限不启动请求，不静默删图片或截断结构。局部截图必须有源像素裁剪区域或明确已裁剪说明；第二张只用于显式对比。数值patch禁止图片。

Grok官方`HeadlessPrompt::from_file`将.json解析为ACP内容块。已安装1.0.5的help及空数组文件在模型前的拒绝独立确认该协议。大文本/图像使用`--prompt-file`，保留schema原生参数及工具禁用约束；只移除prompt里字节相同的重复schema。真实Windows转义后的argv限31,500单位。临时payload关闭/fsync后交CLI，完成/失败/取消均删除该文件，内容hash与大小进入receipt。

作者修复不改provider-original。JSON Schema独立错误、数值类型/范围、from/to缺失属性、选择器、CSS声明值URL、DOM同构、HTML/材质/语义问题一次聚合。原stage片段和CSS按原字节迁入cue的本地事务；旧text/accent角色别名及CSV selectors只做确定性元数据转换，颜色/比例/选择器集合不变。其他已知叶节点及CSS声明值由一次严格白名单patch处理；span、类型、完整diff、完整契约均重验。结构或同构问题一次只重做一个候选，另外两稿仅发送标签结构签名；每候选最多一次，最多三次候选请求，加最多一次patch。迟到/取消在请求前后和最终提交前由父cancel_check守卫，独立子ID、原后hash、路径diff、耗时、预算和服务返回用量保留。

新生成另外约束正文及其作者祖先的首帧opacity/scale，隐藏副本和装饰不混算；只对新生成的ledger开启，不改变旧导入schema。实际像素与审美仍须直接审核，技术通过不等于用户认可。

证据：60项局部预算/聚合/旧修复回归通过。df50离线生产路径argv10,671，原图1920×1080/311,221bytes→960×540/68,982bytes；文件110,648bytes，完整schema保留。授权后真实DeepSeek cfd一次7字段通过；fbbc首次数值/元数据混合返回因schema对象冒充值被拒，转换确定性元数据后第二次仅2数字通过。三次实际HTTP返回共4,921tokens；接口未返回美元费用，不估造。记录在archive/2026-09-12-storage-boundary-cli/evidence/budget。
