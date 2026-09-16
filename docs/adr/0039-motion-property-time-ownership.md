# ADR0039：MotionSpec 的实际节点与整数时间所有权

2026-09-16，Accepted。

请求 8aa7c98cd3b74918ad9b37d3fe2538ea 的红石候选在 500ms cue 中出现伪冲突：breathe 结束于 0.42500000000000004 秒，resolve 开始于 0.425 秒。原 Python 只比较 selector/phase，浏览器比较实际元素但累加浮点时间，导致两个验证器结论不同。

Python 与共享 GSAP runtime 使用整数微秒计算相位边界、轨道窗口与 repeat 上限。区间为半开区间；repeat/yoyo 细分原窗口而不延长。正文的顺序入场、保持、出场合法。不同 selector 命中同一 DOM 节点时，仍按节点和属性判断。零长度相位为确定性的瞬时赋值，不拥有时间区间；50–100ms 的稳定姿态仍须通过正常时间窗口的源轨道冲突验证。

静态 class/子级/后代/有限子项选择器由共享 DOM 匹配器解析；动态 words 在实际浏览器展开后再次预检。错误包含节点、属性、两条作者轨道与换算窗口。局部修复仅授权相关 start/end 或缺失目标 selector，保留 from/to、动作和其他候选。创建 GSAP timeline 前执行预检，失败不残留实例；重新挂载前 revert 旧 context。

证据：`tmp/minecraft-motion-20260916/replay-before/result.json`、`replay-after/result.json`。`scripts/verify_motion_ownership.py` 覆盖三实例隔离、重复 mount、随机/倒退 seek、真实别名冲突、失败清理及重新挂载；`tests/test_motion_ownership.py` 覆盖 Python 等价规则。此决定不改变工程或 MotionSpec 序列化 schema。
