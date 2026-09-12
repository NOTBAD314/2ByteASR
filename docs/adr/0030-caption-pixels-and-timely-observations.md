# 0030 — 预备字幕像素与及时媒体观察

状态：Implemented，2026-09-12。扩展ADR-0025；ADR-0002的单一PlaybackClock继续有效。冻结与完整矩阵验收另记活动计划。

无动画HTML实屏在60fps第62/63帧空白：快照/DOM预热没有准备真实像素，B成为活动cue后A画布先hide、前景所有权进入NONE，随后浏览器捕帧/解码才发布B。仅修像素预取仍有1–3帧旧A：75ms actor心跳才排空已经到达的属性事件，150ms生命周期同步再更新Clock，视觉tick之后还有独立16ms队列。

采用以下边界：

- CaptionPixelCache持有不可变快照，独立后台线程准备QImage。Web预取租用独立浏览器页，不改变当前live页。键含项目/映射/视觉revision、完整快照hash、viewport/DPR；待办最多8，像素LRU32MiB，关闭丢弃在途结果。准备失败不伪造READY。
- 当前及后续cue后台准备，边界取已经解码的真实首帧，cue/像素/worker generation在同次提交绑定。Web有效绑定参加所有权检查，不能被旧fidelity identity判成NONE。动画首帧只在其首个60fps时间窗口使用；较晚seek仍向真实时钟请求正确动画帧。
- mpv actor播放期间每4ms非阻塞读取已到达的属性事件，仍仅每75ms主动heartbeat。无GUI同步IPC。观察包含同一快照的pause/rate/seeking/epoch；visual tick及时送入唯一Clock，保留代际、暂停意图、精确seek及反向拒收规则。
- 新鲜视频观察按接收年龄推进；必要时立即对齐前向值，旧/反向观察继续原有平滑。已按16ms节拍生产的visual tick不再进入第二个16ms队列。下个cue开始或当前cue结束安排一次deadline，届时重新采样同一个Clock；没有独立推进时间，没有修改cue端点，没有epsilon。

源码同一三路无动画夹具实屏：native/static/HTML第54–59帧A，第60–66帧B，39边界帧均有正确正文像素；内嵌帧号解码100%。42局部回归通过。实际PGS/视频帧锁同步没有被引入；该短测不能代替其他帧率、长工程、运动主题、导出、性能与冻结门。证据见活动计划及archive/2026-09-12-storage-boundary-cli。
