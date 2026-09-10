# ADR 0021：ASR任务绑定不可变ProviderSnapshot

状态：Accepted，2026-09-10。范围：Stage8/9、其预检/重试/缓存；不更改工程或settings持久化schema。

## 背景
UI保存配置整体重绑core.RUNTIME_SETTINGS，Stage9曾持有星号导入时的旧dict。打印/缓存可标DeepSeek而实际发往旧CLI。仅deepcopy旧flat字段不能解决profile与transport分裂。

## 决策
- `asr_provider_snapshot.resolve_provider_snapshot`从当前active profile及服务规范解析一次；不读取Stage9旧flat字段。未明确选择CLI profile时拒绝推导CLI；custom为HTTP。`RuntimeContext`持有快照，任务中UI切配置不改变已提交任务。
- 快照包含provider/profile稳定revision、model、kind/transport、脱敏endpoint身份、protocol、capabilities、独立timeout policy与prompt/schema版本。完整端点与凭据仅存私有不可变tuple，repr、诊断、cache manifest不含凭据；可信typed marker使生产endpoint/adapter解析器返回冻结端点。
- Stage8/9及可选二轮校验复用现有ProviderService。只有快照请求启用独立queue/connect/read_idle/total预算；不发隐藏HTTP readiness请求，不继承另一批次的circuit拒绝，不在broker偷偷重试。批次负责有限重试及可审计fallback。
- HTTP保持OpenAI-compatible协议，`asr_http_transport`仅承接快照请求的单次HTTP执行、取消与元数据；绝不切换到CLI。connect与模型TTFT不可独立观测时为null，first_activity是响应体活动，不能冒称模型首token。
- grouped key包含同一snapshot、输入/边界hash、speaker、算法与prompt版本。新整阶段文件按signature另存；旧grouped.json和旧partial均不删除。只有逐字符与边界验证后的AI结果写成功缓存；fallback/local/未验证结果不写。
- 原文输出从不可变输入切片，旧本地护栏可选边界，不能借显示清理更改标点/空格。数字boundaries协议不变。

## 后果与限制
源码开发目录与冻结应用用户目录可能有不同active profile；验证工具必须显式记录读取哪份配置，不能默默改成期望厂商。旧grouped身份不完整时会miss；不要求重新跑1–8即可复用polished重放。

同步requests的DNS/建连阶段没有独立可观测connect耗时，取消会立即结束调用方等待；已取得response后关闭所属socket，尚未取得response时可能等待底层连接收尾，记录transport_cleanup_pending。不把此边界隐藏为所有网络层都在同一毫秒强制终止。

## 证据
`tests/test_stage9_*.py`、现有Provider/队列定向回归；实际102字一次2.109s、7批13.140s均DeepSeek HTTP 200且原文一致；相同输入7/7缓存命中0请求。细节见本轮exec plan及tmp/stage9-provider-snapshot。
