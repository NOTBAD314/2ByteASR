# ADR 0034 — 桌面媒体接入与单实例 IPC

状态：Accepted，2026-09-15。

## 背景
文件选择、拖放、CLI 和外部文件管理器必须进入同一现有媒体业务；第二次启动不得初始化另一套模型或项目状态。

## 决策
- MainWindow.media_paths 继续是素材选择唯一业务状态。DesktopIntake 仅持有待验证请求，异步校验后复用原合并与 UI 刷新逻辑。GUI 选择替换，外部与拖放追加；识别运行中等待，不变更正在执行的任务。
- 标准库 argparse 在重型导入之前解析 positional/--import/--help；根启动器保留调用者 cwd。
- 复用 SingleInstanceGuard Windows mutex + QLocalServer/Socket。换行 JSON v1 + 请求 ID + ACK；ACK 代表接收，不代表验证成功。限1MiB/4096路径/64启动请求/1024去重ID。应用就绪前缓冲，跨实例交接前台 PID 权限。
- 活进程所有权不可抢占；转交失败后可有限重试 acquire，崩溃释放锁后恢复；无响应活实例提示用户处理。
- 导入不启动 ASR。清理上一 Studio 识别附件目标，保留工程和编辑内容；不建立第二套导入/搜索服务。
- Everything 搜索属于 DOpus 原生能力；Listary 为全局入口，只通过官方路径参数交给应用。用户配置外置备份，可独立移除。

## 后果
没有新重型依赖。慢路径校验不会阻塞 GUI，但不可达网络路径可能延迟后续校验；本轮不增加网络访问超时服务。Windows 命令行长度仍有上限。可读性校验不替代解码，逐文件业务异常沿用 service.py 的隔离。

## 证据
23 项相关测试、真实源码/冻结/根启动器矩阵与 Build Truth 见 tmp/windows-file-workflow；使用和边界见 ../integrations/windows-file-workflow.md。物理按钮和 Listary 动作点击的自动化限制须与配置/协议验证分开报告。
