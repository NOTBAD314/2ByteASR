# 0127 线上词库：一个 Git 仓库加签名目录，GitHub 为源、GitCode 镜像；安装成普通个人词条，更新不碰用户改过的行

日期：2026-10-17　状态：采用（源码，未打包；线上仓库已于 2026-10-17 发布首批 7 个词库，签名密钥 `ca0787882b1f6c4d`）　相关：[0120](0120-gitcode-mirror-for-updates-site-and-releases.md) 更新器同时问 GitHub/GitCode、[0126](0126-mcp-client-config-quit-first-and-glossary-tools.md)

## 背景

- 用户 2026-10-17：“各个用户可以上传自定义的词库到上面，而其他用户也能通过这个线上词库下载他们写好的词库……最好也能让中国用户也能普及和使用得了。”
- 同一天整理用户自己的 7 个个人词库时看到：一条确认的别名（from≠to）会把识别结果里所有这段文字按字面替换，没有词边界（`落地→跺地` 把“落地窗”改成“跺地窗”）；把外号改成官方名的规则（`大招→终结技`、`AK→狂徒`）会改掉主播说的原话；含汉字超过 15 个的词会让百炼录音文件识别整批失败。别人整理的词库如果直接生效，这些问题会传给所有人。
- 维护者只有一个人，没有服务器和预算。程序没有账号、没有自己的后端、没有统计。
- 在中国大陆：`raw.githubusercontent.com` 常被解析成 0.0.0.0，GitHub 时快时慢；GitCode 的 API 匿名可读（`api.gitcode.com/api/v5/repos/<仓库>/raw/<路径>?ref=main`，2026-10-17 实测）。GitCode 条款写着未登录访客“不能下载”，目前没有执行。若在大陆架服务器接收用户内容，要 ICP 备案并承担实名、审核、投诉的责任。
- 2026-10-06 的社区词库计划（浏览、预览、订阅、个人覆盖、维护者发布）因用户缩小范围搁置，没有留下可用代码。

## 决定

1. **线上词库是一个 Git 仓库** `2ByteASR-glossaries`：GitHub（`NOTBAD314/2ByteASR-glossaries`）为源，GitCode（`Notbad314/2ByteASR-glossaries`）镜像。内容是 `index.json`（目录）、`index.json.sig`（签名）、`libraries/<id>.json`。不架服务器、不加账号、不加统计。（用户选择，方案页第 1.1 项。）
2. **程序同时问 GitCode 与 GitHub，先拿到有效签名的目录就用**，另一个来源有 3 秒补上更新的目录（`serial` 更大者胜），和更新器 `_stable_manifest` 一样。GitHub 不通时依次试 `ghfast.top`、`ghproxy.net` 代理。一天最多联网一次，离线时显示上次缓存的目录并标明“离线”。
3. **签名用独立的线上词库密钥**（Ed25519，与更新清单同一签名格式），私钥在仓库外、Windows DPAPI 加密（`%USERPROFILE%\.2byteasr-release\glossary-hub-signing-key.dpapi`）；程序只信任 `glossary_hub.TRUSTED_HUB_KEYS` 里的公钥。不复用发版密钥：词库仓库出错，签不出程序更新。还没有可信公钥时，线上词库面板显示“还没有上线”。
4. **每个词库文件的 SHA-256 写在已签名目录里**，下载后对不上就换下一个来源，全部对不上就不安装；所以文件可以来自任何镜像或代理。
5. **安装 = 写成普通个人词条**，经同一个原子写入。同名游戏的个人词库只有一个时装进去，否则新建；用户已有的同键词条保持不动，和用户别名冲突的行不装。每行的 `provenance` 由安装程序设为 `user_confirmed`（用户在预览里勾选过），绝不照抄文件里的值。
6. **改字规则安装后直接生效，但共享检查给出提醒的规则（两字以内、普通词、扩写、截断、很短的英文）在预览里默认不勾**；用户可逐条改，也可一键“勾选已核对的规则”（投稿人标了 `verified_audio` 的）。（用户选择，方案页第 1.3 项。）
7. **安装记录**：词库条目加可省略字段 `hub`：`{id, version, sha256, title, installed: {"from→to": 分类}, declined: [...], created, installed_at}`；线上来的每行加 `hub: "<id>@<版本>"`。旧版程序忽略这两个字段。“用户改过”= 行带标记但 `from/to/分类` 与 `installed` 不同（`edit_learned_mapping` 会保留行上的额外字段，所以不能只看标记）；“用户删过”= `installed` 有、现在没有。
8. **更新只替换线上来的、用户没改没删的行**；用户改过的行去掉标记变成用户自己的；删过和没勾的进 `declined`，以后不再默认勾选；线上删除的行一起移除；冲突列出不写。**移除**只删线上来的、没改过的行；安装时新建、移除后变空的词库一并删除。
9. **投稿不经服务器**：程序用同一套检查（`glossary_lint`）挡下冲突、链式、超过 15 字等问题，只导出词、分类和“实际音频核对”标记（理由、来源、任务编号、日期留在本机），存到下载文件夹，复制好标题和说明，打开 GitHub（预填标题和说明）或 GitCode（Issue 列表）的投稿页，由用户附上文件。维护者审核后用 `scripts/glossary_hub.py add/check/build/sign/publish` 发布。（用户选择，方案页第 3 项。）只发布审核合并过的文件，比较接近“维护者出版”而不是“谁都能直接上传的平台”。
10. **授权 CC0 1.0**，投稿前要勾选同意。（用户选择，方案页第 4 项。）第一批内容是用户 2026-10-17 整理好的 7 个词库（方案页第 4.2 项）。
11. **共享检查一处定义**（`twobyteasr/glossary/glossary_lint.py`），程序投稿、安装预览和线上仓库的 CI 都用它；仓库里放的是复制件（`tools/`），只依赖标准库，有 jieba 时多查普通词。

## 影响

- 代码：`twobyteasr/glossary/glossary_lint.py`、`glossary_hub.py`、`glossary_hub_repo.py`、`glossary_hub_ui.py`（新）；`main_ui_glossary.py` 工具栏加“线上词库”“投稿”两个入口；`scripts/glossary_hub.py` 与 `scripts/glossary_hub_templates/`（新）；界面文字 71 条（英、日、韩、繁中）。
- 用户数据契约：个人词库条目多一个可省略字段 `hub`，线上来的行多一个可省略字段 `hub`；词库文件其余格式、工程格式、设置不变。新增缓存 `%LOCALAPPDATA%\2ByteASR\glossary-hub\`。
- 2026-10-17 已做：生成线上词库密钥（`ca0787882b1f6c4d`）并写进 `TRUSTED_HUB_KEYS`、创建 GitHub 与 GitCode 公开仓库、签名推送首批 7 个词库。公钥要随下一版程序发布，用户才看得到线上词库。线上仓库用 `.gitattributes` 固定换行（`*.json -text`），否则 Windows 的 `autocrlf` 会让本机克隆的哈希和签名目录对不上。
- GitCode 若开始执行“未登录不能下载”，大陆用户会退到 GitHub 代理；那时再加魔搭等来源。
