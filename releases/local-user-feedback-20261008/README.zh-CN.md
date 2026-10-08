# 2026-10-08 用户反馈修订（本机日常版）

使用原根入口 `2ByteASR.exe` 或原快捷方式。实际程序：`../../dist/2ByteASR/2ByteASR.exe`，channel `local-user-feedback-20261008`，构建 `2026-10-08T07:48:58Z`，git `26684ecfdd008add6571e7690945f875670eebcd` dirty。

- 最后一个工程、失联工程删除清理最近记录与索引，旧扫描不会复活；未创建库目录为空态。
- normal/maximized 最小化再恢复保留状态，最大化填满可用工作区。
- Alt拖动复制选中字幕/媒体；原块保持，新ID与关联AV/样式保留，一次撤销。
- 时间轴“添加字幕”（或T）在播放头新建并进入文字编辑。
- Ctrl从字幕块中部左右拖动改变选中块时长：起点保持，终点同增量，最短50ms。Ctrl单击仍可多选。
- 设置→存储与缓存→模型下载目录→浏览→保存更改。新下载和断点临时文件跟随新目录；已有模型留在原处继续可用，不自动搬迁。活动任务或无效路径禁止变更。

验证：6个定向测试文件47项通过；源码自然175%23门/受控Qt1.25严格版24门；独立冻结自然175%24门、原根受控Qt1.25实际GUI24门。正常退出0，关键截图人工查看。原根最终桥接结果：entry PID102044→GUI PID208320，entry/gui exit0，实际EXE位于dist，身份同固定输入。BuildTruth1111raw/590compiled/7inputs/8assets errors0。

Source SHA256 `8149fb8c74122377be02d496d9fd74c0381d4bd8ef42263ad34b1f3947728fec` /1130，EXE SHA256 `b907db7ea245cab5060640fa6110e3a43d8b5cf0cbeb49a7f1b2f6627174e2da`，17416文件。完整前版17405文件在`previous-daily/2ByteASR`，前版EXE `e4d79e9bac9269fe2fab995b297ecd521e01a7aaf2d577e666f0f270b24248c3`。源指纹输入固定，Python许可材料按精确构建环境收集规则补齐；其他共享工作区修改保持，本轮提交不包含全部dirty内容。

`source-fixed`为本轮构建输入与依赖，`evidence`保留JSON、截图、正常入口命令、构建日志、桥接脚本与旧测试baseline对照。首源码IPC超时/空態失败在原tmp保留；根r1 driver按launcher先退出过早返回，实际GUI稍后完成，r2才签真实GUI exit0。模型目录设置截图是在Save前即时捕获，保存值由JSON门验证。未验证多物理显示器/系统125%设置或整套模型下载/搬迁；旧test_studio_timing两项失败在修改前baseline同样出现，全仓测试未签收。

恢复：先保存工程并正常退出，执行`powershell -File .\restore-daily.ps1`只读查看；显式`-Restore`才同盘恢复完整前版，当前版本保留在withdrawn-current。脚本不结束进程，不改工程、配置或模型。未执行恢复。无需移动或复制模型权重。
