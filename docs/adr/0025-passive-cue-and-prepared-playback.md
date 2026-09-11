# 0025 — 播放活动字幕与预备呈现

状态：2026-09-11 接受；源码与短工程证据见当日 cue-boundary-balatro plan，冻结验收单独记录。

背景：播放跟随仍调用正式select_cue；其事务重冻完整识别元数据、滚动列表并让时间轴静态缓存失效。Web时钟短暂越界也会销毁页面，重新加载126–151ms；温热Web仍创建随后丢弃的备用位图。

决策：StudioSession.active_cue_id/active_cue_ids为瞬时播放状态，selected_cue_id只归人工编辑/审核。播放活动不发数据事务、不写持久化scope；CueTableModel专用ActiveCueRole和时间轴旧/新矩形paint承担被动标记。selection-only revision只更新提交序号并共享已冻结渲染内容。

PlaybackCaptionCache持有不可变render revision，在持久后台线程物化私有项目，提前解析当前及每轨后续两cue。键为project/mapping/visual revision/viewport/cue，最多96快照；项目替换与关闭取消缓存。GUI只取已准备的样式、路由、内容hash与Web配置，冷请求等待ready，不能同步回落解析。

Web HTML按主题内容缓存，同一浏览器租约跨cue换绑。时钟暂时无活动cue只暂停工作，明确stop/工程关闭才退出。浏览器保存最多六组预建cue节点，当前只挂载一组；换字保持舞台/字体/页面，卸载旧运动上下文后按同一时钟驱动。已有真实Web帧时不再生成备用Qt位图。首帧PNG经latest-only后台解码后才进行Qt资源绑定，旧generation与时钟仍拒收。

后果：被动播放不会改变编辑位置；用户必须主动选择才能改变检查器目标。首条冷主题仍需加载，浏览器捕帧传输延迟与GUI cue边界耗时分别测量，不用平均FPS或低handler耗时掩盖字幕首帧延迟。现有多Web同屏所有权范围没有在此ADR扩大。

证据：tmp/cue-boundary八组原生矩阵，每组32起点/7.65秒；Web最终双轨/真实旧元数据P95 6.9766ms、max7.1677ms；单页面31次预建节点命中，0 GUI JSON/hash/字体/HTML/PNG解码调用。WGC实际帧号另存visible-content.json；原用户工程未提供，不能宣称其200ms视频停顿已经原样复现并关闭。
