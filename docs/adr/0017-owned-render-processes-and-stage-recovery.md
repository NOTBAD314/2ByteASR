# ADR-0017：受控渲染进程与分阶段恢复

状态：已采用，2026-09-09。

## 背景
用户实测意外Node窗口、多轨无声、阴影输入恢复旧值和AI第二阶段300秒超时。本轮限定90分钟，只修复具体所有权/恢复边界。

## 决策
- OAuth仅由UI显式登录标记进入broker。播放/渲染使用独立的私有Node命令与预加载策略，不借用登录命令、TTY或用户Node环境。Node内部Chromium/CLI启动也隐藏；本地渲染服务只绑定回环地址。诊断默认后台记录，日志不成为进程终止授权。
- 音频恢复只回收持有的本次Popen，连接与generation拒绝迟到读回；最多3次/30秒重启，恢复时间从当前PlaybackClock请求派生，不重建视频轨道。单个clip的正常尾部不能使其余混音输入提前EOF。
- 阴影等属性编辑有一个cue绑定draft，正式Command完成后再从当前cue的recipe刷新。程序刷新阻断控件信号；不支持的字段明确不可编辑。
- AI概念、主题代码、校验、预览和应用/导出具有独立操作身份与计时。前一阶段成功即保存，后一阶段失败只重试该阶段。完整可解析JSON无需等待CLI EOF；安全校验仍是进入Renderer的必经步骤。设计、模型及已应用项目不因超时降级。
- 2026-09-09恢复轮：主题代码默认总时限900秒、无活动240秒，概念仍300秒；显式调用deadline覆盖该次阶段预算。Provider取消/截止由compiler拥有，GUI只展示活动与状态，避免独立计时器把具体错误改成cancelled。完整合法分节主题与完整assistant正文均无需等待CLI EOF，短grace后只结束拥有的请求进程；stdout/stderr原始事件经脱敏保留在独立JSONL。
- 本地模板是用户显式选择的恢复动作，不自动替换AI结果、不改Provider设置；候选/所选ID保留，模板必须通过同一parser/renderer与导出门，UI及档案标注LOCAL_FALLBACK。当前支持本轮北极熊字幕候选。

## 证据与限制
69项不同定向测试及225.218秒真实录播流程19项通过；原始Node弹窗尚未定性。唯一真实grok-4.6代码请求275秒仍无正文，因此Provider成功生成不算关闭。没有新增工程/settings schema；没有重做Timeline、Balatro或ASR。详见[限时计划](../exec-plans/active/2026-09-09-four-p0-short-closeout.md)。
