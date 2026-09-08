# ADR-0009：自动保存的媒体图事务边界

状态：Accepted · 2026-09-08

## 背景
原子替换仅保证文件完整，不保证序列化时媒体图已提交。PersistenceRevision 手写视频字段还遗漏 effects/playback_rate；多个实例写同一快照路径会互相覆盖。

## 决策
- GUI线程只在StudioStateRuntime无活动事务时捕获PersistenceRevision，媒体池/视频轨/音频轨/关联组由完整dataclass转为独立的不可变DTO。事务中autosave延期，显式保存拒绝半成品状态；undo/redo后的图沿用同一捕获入口。
- 每个Studio页持有随机session_id，后台、flush与close写同一会话快照并共用写锁；generation防止迟到写覆盖本会话的新版本。不同实例保留独立文件。
- autosave元数据包含完整图摘要与每轨clip数量；读取前校验摘要，from_dict后复核轨数/clip数不变。图引用继续由既有验证器检查。坏候选跳过，不能静默修补吞轨。
- 继续使用临时文件、fsync、os.replace。工程schema不变；旧版无完整性信封的工程/快照仍可读。

## 后果
快照可证明自身完整，并避免并行实例物理覆盖。会话之间没有共享逻辑时钟；恢复默认选最近有效候选，不自动合并不同实例的编辑，不以“轨数最多”推断用户意图。会话文件保留，后续可独立设计历史清理策略。

## 证据
`tests/test_autosave_media_integrity.py` 5项通过。真实子进程在fsync后、replace前被杀，上一份三轨/三clip文件保持原字节；同时覆盖活动事务、undo/redo、完整效果字段、代际写入、并存实例、摘要损坏及replace异常。
