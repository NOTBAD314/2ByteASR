# 两轮候选已合入日常入口（2026-10-06）

现在直接使用 [根日常入口](../../2ByteASR.exe)。稳定启动器保持原字节，实际转发到 `dist/2ByteASR/2ByteASR.exe`；本轮识别修订和指定的完成页/码率候选修改已一起进入该完整整包。

## 合入范围与准确身份

- 识别任务/媒体/工程独立身份、确切结果引用、幂等/取消/旧回调保护、来源交接、稳定有限布局槽、人工/关键帧预览保护、本地已确认别名与昵称时间span、可选联网总预算和受保护批量请求、异步波形时钟及worker UTF8。
- 上一候选的完成页约88%宽幅、顶部及正常字号、主次共列；目标视频码率沿可见配置/提交/队列/实际编码生效。此前五项姓名、来源、持久布局和术语修订保留。
- 对1047封存输入核对当前源0差异；上次17个关键文件及共享UI2方法/导出3方法字节相同。没有合并冲突，本次产品代码修改0，复用最后已验整包，未混合复制单个EXE/DLL。

版本0.5.0，build channel仍为 `local-recognition-correctness-20261006`；Source SHA `3100be73977a72a1a36b248f588bcb7b513a4d1a955e1ffd6ca0e94b287165e4` /1047，日常EXE SHA `7f22a0240dcdbc0199f7f793df07465f1bfececa55f30104bbf7ebe5b7cb208d`。构建时Git dcdc4e0d/dirty=true，完整封存源码仍在 `tmp/recognition-correctness-20261006/build-r1/source`；后续文档提交不改变产品源身份。

[两候选联合核对](../../tmp/daily-candidate-integration-20261006/candidate-union.json)、[日常最终Build Truth](../../tmp/daily-candidate-integration-20261006/build-truth-daily-after-runtime.json)、[完整签收](../../tmp/daily-candidate-integration-20261006/final-handoff.json)。

## 本次实际复验

| 实际入口/检查 | 门数 | 证据 |
|---|---:|---|
| 合并候选自然Windows DPR1.75完成页 | 1378 | [原始回执](../../tmp/daily-candidate-integration-20261006/candidate-completion-natural-r1/result.json) |
| 合并候选真实码率控件 | 155 | [原始回执](../../tmp/daily-candidate-integration-20261006/candidate-export-controls-r1/result.json) |
| 合并候选完整159.4秒导出 | 95 | [原始回执](../../tmp/daily-candidate-integration-20261006/candidate-export-full-r1/result.json) |
| 实际根入口：57条真实识别结果/Studio/导出 | 117 | [原始回执](../../tmp/daily-candidate-integration-20261006/root-recognition-r1/result.json) |
| 实际根入口：完成页Qt DPR1.25三语宽窄操作 | 1382 | [原始回执](../../tmp/daily-candidate-integration-20261006/root-completion-1.25-r1/result.json) |
| 实际根入口：编码中取消/重试/同名成片保护 | 263 | [原始回执](../../tmp/daily-candidate-integration-20261006/root-export-edges-r1/result.json) |

以上各组均正常GUI、provider0、自然退出0；覆盖有交叉，不加总成唯一用例数。三个根入口回执分别验证 root父PID→准确daily GUI PID/image，并记录启动器与GUI实际退出0。私有桌面未切换，控制倍率不代表改变用户物理Windows DPI。

完整真实洛克工程62cue/9人工改字、1080p60/159.400秒/9564帧：目标10000→实测视频10327.760753kbps，偏差+3.2776%。本次新生产成片209910881bytes，SHA `f2986853c2d6406aa45f8606d8d580b7c3d6565438c704e37491504e5458d14e`，与上一候选完整成片字节一致；全片解码通过。[真实完整成片](../../tmp/daily-candidate-integration-20261006/candidate-export-full-r1/exports/full-10000.mp4)、[两个实际导出的SHA对照](../../tmp/daily-candidate-integration-20261006/full-export-old-new.json)。取消测试先确认实际主编码进程活跃，再点正常取消，未发布取消成片，正常重试成功。

根入口117门通过原cold3结果引用打开真实57cue对象，67653ms/AV入点0，18.4/25.11/21.6/26.1秒seek及播放/窗口变化、save/undo/四格式/13秒生产MP4保持。[根入口压制](../../tmp/daily-candidate-integration-20261006/root-recognition-r1/video/live-r3-15-28.mp4)、[CHIOCHOO帧](../../tmp/daily-candidate-integration-20261006/root-recognition-r1/burned-CHIOCHOO.png)、[autumn帧](../../tmp/daily-candidate-integration-20261006/root-recognition-r1/burned-autumn.png)。已直接查看两帧，规范大小写完整、底部位置正确；这不是本轮新ASR或真人听审。

## 整包与用户数据

日常17325文件/1947793987bytes与已验候选全相对路径、字节和SHA一致，运行后再核零新增/缺失/变化。旧日常17361文件/1952634916bytes全部保存到 [previous-daily/2ByteASR](previous-daily/2ByteASR)，与提升前逐SHA一致；未删除旧包。根launcher SHA `53772f41ad8c7371b4eccbdbb97240157abf9e1bfdf5fa30578c32de1e78c525` 保持。提升前检查无运行日常会话，不结束用户进程；原工程、媒体、词库、设置、登录及输入25文件SHA保持。[日常全树](../../tmp/daily-candidate-integration-20261006/daily-tree-final.json)、[旧包保全](../../tmp/daily-candidate-integration-20261006/old-daily-preserved.json)、[原件保护](../../tmp/daily-candidate-integration-20261006/protected-after.json)。

需要回退时应先关闭日常程序，完整还原上述旧onedir目录至 `dist/2ByteASR`，根启动器继续保持；不要混用单个模块。备份目录本身可用于独立启动检查。

## 保留的验证边界

本次没有新模型/ASR/云端调用、Setup/注册表/远端发布。当前Grok4.7拒绝和成功云端同质量性能对照仍属 [原识别活计划](../../docs/exec-plans/active/2026-10-06-recognition-identity-timing-terms-performance.md)；未因此更换型号或查询账号模型目录。原个人词库缺少两目标别名，正常UI确认后只在隔离副本验证，不给个人库悄悄补写。真人听审、物理IME/DPI、GPU/并行分段及实际音频stream-copy未验证；此前AAC192k行为保持。详情继续见 [识别候选完整证据](../local-recognition-correctness-20261006/README.zh-CN.md) 与 [完成页/码率候选完整证据](../local-completion-bitrate-20261005/README.zh-CN.md)。
