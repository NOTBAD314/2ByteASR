# 完成页次级按钮对称与完整主体垂直平衡

直接运行根目录 `2ByteASR.exe`，正常转发新版 `dist/2ByteASR/2ByteASR.exe`。本轮只调整完成页布局和验证模块的等待起点；识别、三层状态、缓存、重试、保存、导出及原有功能连接保持。

## 三按钮外框与完整主体

三个默认次级按钮均272×50逻辑像素、8圆角、24横距；三列总宽864，在1120内容宽内左右各128。中英日切换后按钮矩形逐项精确相同，更多操作保留相同宽高。窄窗同尺寸单列居中，四可见操作使用对称2×2或必要的单列。主卡至次级组统一64逻辑像素间隔；摘要、两折叠栏、主卡内部块距12，保持原卡高与圆角体系。

summary＋两folds＋cards＋secondary作为完整主体，弹性只分配到主体上方4、下方5；折叠栏与主卡之间没有内部弹性洞。以下均取最终实际root正常窗口回执，同视口/语言/DPI与上轮比对，未裁切整窗：

| 场景 | 主体中心 | 顶部空白 | 底部空白变化 | 减少比例 |
|---|---:|---:|---:|---:|
| 普通 | 49.1667% | 74 | 162→86 | 46.91% |
| 最大化 | 47.7444% | 213 | 362→261 | 27.90% |

普通底部162→86，减少46.91%；最大化362→261，减少27.90%。额外150%倍率实际DPR2.625：普通完整主体中心49.6069%、顶部46、底部99→51，减少48.48%；最大化中心49.3243%、顶部59、底部129→68，减少47.29%。

上轮仅主卡中心45%–58%的视觉目标，按用户本轮要求替换为完整主体46%–50%与同尺寸底空减少门；业务验收保持。这是新视觉目标，不把旧主卡门说成仍通过。验证模块现在在 `next(self.steps)` 完成后读取 `after_step` 并开始后续等待，截图不消费点击后的等待；前轮高DPI首轮异常及未进完成页的observer记录仍保留在[前轮交付](../local-completion-layout-20261005/README.zh-CN.md)，未把该异常声称为已经因果定位。

文字适配结论限定完成页区域，素材长文件名按原规则省略并保留完整tooltip；全局顶栏保持。三个主操作仍为导出字幕、打开字幕工作台、完成并返回主菜单；无强制SRT导出，保存失败阻止静默返回，Studio压制保持。

## 真实整窗截图

[用户原图](screenshots/before-user.png) · [普通](screenshots/root-r1/01-real-completion-whole-window.png) · [最大化](screenshots/root-r1/02-maximized-whole-window.png) · [窄窗顶部](screenshots/root-r1/04-narrow-top-whole-window.png) · [窄窗底部](screenshots/root-r1/04b-narrow-bottom-whole-window.png)

[英文](screenshots/root-r1/05-language-en-whole-window.png) · [日文](screenshots/root-r1/05-language-ja-whole-window.png) · [展开任务与日志](screenshots/root-r1/03-details-and-log-expanded-whole-window.png) · [四操作窄窗顶部](screenshots/root-r1/coverage-four-action-narrow-top-whole-window.png) · [四操作窄窗底部](screenshots/root-r1/coverage-four-action-narrow-bottom-whole-window.png)

[额外150%倍率普通](screenshots/root-scale150-r1/01-real-completion-whole-window.png) · [额外倍率最大化](screenshots/root-scale150-r1/02-maximized-whole-window.png) · [额外倍率展开](screenshots/root-scale150-r1/03-details-and-log-expanded-whole-window.png)。全为实际根入口GUI原生PrintWindow整窗，未合成控件；普通实际DPR1.75。[完整主体/三语外框实测](evidence/actual-root-layout-summary.json)。

## 身份与验证

- 日常 0.5.0/local-completion-symmetry-20261005；Source SHA `99cbef662fc3405e80eecef94497006c5070cf8253e8a57646eb7ab218720c34` /1027产品输入；EXE SHA `f359c940b48cec5c58dea3a44a61e023dd40ad2b85671def4472aee7265e4e73`，14650685 bytes。构建git `818d1ab0bfa265c4bee5de746cc6d54ae32db6b6`，dirty=True，封存源与精确产品增量共同保全。
- Source、候选及实际root各普通/额外倍率六组，每组1225门通过，同覆盖不累加为独立用例。28项定向行为回归通过；10个原信号连接和原菜单回调的AST核对保持。根launcher与父PID/准确image确认的自有GUI均自然exit0，provider0。
- 两Build Truth 1010原文件/532模块/7构建输入/8资源，errors0；候选/日常17305文件全相对路径/bytes/SHA一致；旧17305文件整包完整保全。
- 5586固定新保护项：5584字节相同、仅2预期产品更新，startup-trace追加0；用户原报告、工程、人工字幕、词库、配置、密钥、登录和原截图保持。
- agy审美skill保持前轮已移除状态，非本轮再次删除；当前有效流程未恢复该要求，普通CLI/provider和登录配置保持。

原真实终态31处理记录→32字幕、6采纳、0文字回退、error0/warning1/review10保持；联网未执行且当前通道不支持。本轮无新ASR/API/外部图审调用，不扩张为状态或业务修复。既有Studio保存副本边界归一化等前轮业务范围见[业务交付](../local-completion-status-20261005/README.zh-CN.md)。未Setup或远端发布。

[普通根验收](evidence/root-r1-summary.json) · [高DPI根验收](evidence/root-scale150-r1-summary.json) · [日常Build Truth](evidence/build-truth-daily-r1-summary.json) · [最终整树](evidence/daily-tree-final.json) · [严格保护](evidence/protection-after-summary.json) · [独立范围审查](evidence/independent-layout-scope-review.json)

## 源码与完整回退

[产品源码覆盖ZIP](product-source-r1.zip)，SHA `6386f2a7e6c6abc4d6297fab86185784613621db1c226c45a81f81c176666b41`，51178702 bytes，1027成员；CRC、逐成员SHA、封存原源及构建输入复用通过。覆盖包本身不是独立完整依赖分发，复建需保留的[完整依赖源ZIP](../local-completion-status-20261005/frozen-source-r2.zip)，SHA `ba5ef1d869d53506454ecdf28d06d41bee866d6092affe6c1d7363e4884279fe`。[归档回执](evidence/product-source-r1-archive-summary.json)。

旧daily完整保留于 `previous-daily/2ByteASR`。回退先退出程序，把当前完整 `dist/2ByteASR` 保全至新目录，再整体换回旧目录；不混DLL，不覆盖用户数据，根启动器保持使用。
