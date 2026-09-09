# ADR-0016：不可变主题草稿与逐帧浏览器所有权

状态：已采用，2026-09-09。

## 背景

生成、精修、工坊、普通预览与导出曾各自读取可变文案/主题。迟到结果可覆盖新请求，导出成功横幅也没有对应当前草稿。六帧独立截图不能证明连续成片正确；实际 MOV 曾在中帧丢失动画层。共享浏览器的后台标签页还会停止 compositor 帧推送。

## 决策

- 一个 ThemeDraft 冻结 request id、工程对象、cue、文字、speaker、scope、provider/model 和规范化主题 hash。每次操作另有不可复用 token；回调必须同时匹配 token、工程与内容。
- 仅当前主题真实六帧通过后才启用应用/保存/导出。取消或失败不覆盖已应用项目样式；可渲染模型结果留作重试预览，不用内置主题替代。
- Design Compiler 冻结同一个 client，先输出三份概念，只实现选中方向。代码与实际像素质量共用最多一次模型修复；renderer故障不消耗生成次数。图片通路支持时仅使用当前模型审查故事板，否则明确未复核。
- 每个 LIVE 消费者拥有独立 headless window/page，同一 browser/process 仍共享。页面导航重置 screencast 状态；暂停/seek前激活所属window，避免后台 pending pause 永不结算。
- LIVE、独立HTML档案与Remotion共享动画时序驱动；短cue按时长拟合，保留读字保持段。Remotion在React render阶段注册截图屏障，layout effect完成动画seek后释放；连续MOV是独立验收门。
- 导出先写独立staging目录，重读JSON/HTML确认hash，再直接加载实际staging HTML验证六帧，最后原子rename发布；旧档案不覆盖。

## 后果与验证

工作区不增加工程/settings schema。原始模型输出全文、部分失败流、结构与像素证据落入独立诊断目录。浏览器窗口均无头，不向用户桌面弹出多个窗口。

源码当前证据见活计划和 `tmp/long-project/20260909-113956`。冻结版、完整性能门和用户主观审美仍须单独验收；不能把 native ACK 当作显示器扫描，也不能用单张中帧替代动态链路。

补充（2026-09-09）：真实导出workspace按钮必须单独验收；手写Remotion props不能证明正式composition捕获（曾漏speaker）。WebTheme正式单段/分段总并发限制为2个页面，保留完整画质及ready屏障，避免1440p60默认8页导致动画准备超时。实际prepared props由只读导出trace保存供透明MOV全帧对照；未验证不得称冻结导出闭环完成。
