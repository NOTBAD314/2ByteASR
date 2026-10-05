# 完成页圆角、折叠栏与主次间距修订

直接运行根目录 `2ByteASR.exe`，正常转发新版 `dist/2ByteASR/2ByteASR.exe`。本轮只调整完成页版式，并删除agy审美skill；识别、状态、缓存、重试、保存与导出逻辑保持。

## 本轮版式

摘要、两条折叠栏、三张主卡统一12逻辑像素圆角；状态与次级按钮统一8。任务与输出、运行日志各占完整内容行，标题在左、箭头在右，默认收起；展开正文同体系，收起释放空间。三主卡到次级操作40逻辑像素留白，按钮横向间距24，窄窗自然换行并逐行居中。文字适配结论限定完成页区域；素材长文件名仍按既有规则省略并保留完整tooltip，全局顶栏保持。

主操作仍为导出字幕、打开字幕工作台、完成并返回主菜单。实际保存失败不能静默返回，不要求先导出SRT；Studio正常压制能力保持。

## 真实整窗截图

[用户原图](screenshots/before-user.png) · [正常窗口](screenshots/root-r1/01-real-completion-whole-window.png) · [最大化](screenshots/root-r1/02-maximized-whole-window.png) · [窄窗顶部](screenshots/root-r1/04-narrow-top-whole-window.png) · [窄窗底部](screenshots/root-r1/04b-narrow-bottom-whole-window.png)

[英文](screenshots/root-r1/05-language-en-whole-window.png) · [日文](screenshots/root-r1/05-language-ja-whole-window.png) · [展开任务与日志](screenshots/root-r1/03-details-and-log-expanded-whole-window.png) · [四操作窄窗顶部](screenshots/root-r1/coverage-four-action-narrow-top-whole-window.png) · [四操作窄窗底部](screenshots/root-r1/coverage-four-action-narrow-bottom-whole-window.png)

[额外150%倍率正常窗口](screenshots/root-scale150-r2/01-real-completion-whole-window.png) · [额外倍率最大化](screenshots/root-scale150-r2/02-maximized-whole-window.png) · [额外倍率展开详情](screenshots/root-scale150-r2/03-details-and-log-expanded-whole-window.png)

以上为实际根入口GUI的完整原生PrintWindow图，未裁掉空白、未合成控件。本机正常DPR 1.75，额外倍率DPR 2.625。

## 身份与验收

- 日常 0.5.0/local-completion-layout-20261005；Source SHA `4cb705226ca9d31d3bc303cb753cf331d20fbc45a2bdb08f42d2e5e4cc6e5e48`，1027产品输入。
- EXE SHA `7247493fcacd4a650a286f3cf3c1baa955197713eaf8424b55a4f3c7e31d397c`，14648559 bytes。构建git `9df3ca0bdb2beac87ebb8395195e03633cc29244`，dirty=True，dirty源码以封存身份和精确增量保全。
- Source、候选和实际根入口各普通/额外倍率共六组，每组1119项通过；同覆盖不累加成独立用例。28项定向行为回归通过。根启动器与经父PID/精确image匹配的GUI均自然exit0。
- 两份Build Truth 1010原文件/532模块/7构建输入/8资源，errors0；新整包17305文件与候选全相对路径/bytes/SHA一致，旧整包17305文件已完整保全。
- 5586固定保护项：5584相同、仅2项预期产品更新；本轮startup-trace及全部原报告、工程、人工字幕、词库、配置、密钥和登录字节保持，诊断append0。
- agy审美skill唯一repo副本已删除，全局两skills目录无副本；当前流程引用取消，历史证据保留。普通agy CLI/provider未卸载，登录/配置保持。

本轮保留真实终态回放：31处理记录→32字幕、6处采纳、0文字回退；error0/warning1/review10，联网未执行且不支持。本轮新增ASR/API/外部图审请求0，不把原有待检查项说成新修复或逐字声学核实。既有Studio保存副本的重叠边界归一化及前轮业务限制见[前轮交付](../local-completion-status-20261005/README.zh-CN.md)。未修改Setup或远端发布。

[正常根验收](evidence/root-r1-summary.json) · [额外倍率根验收](evidence/root-scale150-r2-summary.json) · [日常Build Truth](evidence/build-truth-daily-r1-summary.json) · [最终整包比较](evidence/daily-tree-final.json) · [严格数据保护](evidence/protection-after-summary.json) · [技能移除](evidence/agy-skill-removal-summary.json)

## 首轮高DPI异常与复验

首轮实际根高DPI在英文详情收起后的原矩形门失败，见[失败记录](evidence/root-scale150-r1-failure-summary.json)及[真实整窗图](screenshots/root-scale150-r1/failure.png)。同一未改EXE的第二轮1119原门全通过，未放宽门。静态发现audit等待时间从截图和点击处理前起算，可能缩短点击后的等待；尚未证明该时序就是失败原因，也未建立持续布局漂移。[临时观察脚本记录](evidence/source-collapse-observer-status.json)：两次均未进入完成页，未获得额外UI证据，自有进程已清理；本轮不扩张为审计时序修复。

## 源码与回退

[产品源码ZIP](product-source-r1.zip)，SHA `de94dcfa2f118df57709e7d2f130ea0338931f177f030861bc66fb3898b58ec8`，51176979 bytes，1027成员；CRC、成员逐SHA及不可变源保持通过。此ZIP是1027项目输入覆盖包；完整重建还需保留的[上轮完整依赖源ZIP](../local-completion-status-20261005/frozen-source-r2.zip)，SHA `ba5ef1d869d53506454ecdf28d06d41bee866d6092affe6c1d7363e4884279fe`，不能把覆盖包称为独立完整依赖分发。[归档回执](evidence/product-source-r1-archive-summary.json)。

旧日常完整保留在 `previous-daily/2ByteASR`。需要回退时先退出程序，将当前完整 `dist/2ByteASR` 保留到新目录，再整体换回该旧目录；不要混合DLL或覆盖用户数据。根启动器继续使用，未改关联。
