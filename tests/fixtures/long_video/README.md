# 长影片内容理解的测试资料

十部合成直播的字幕，附人工可读的标注：章节从哪里开始、目标怎样推进、笑点的铺垫和回扣在哪里。
内容全部是为这个仓库写的原创文字，游戏、角色和主播都是虚构的，没有取自任何真实直播或影片。

| 文件夹 | 内容 | 用途 |
| --- | --- | --- |
| `demo/` | `demo-evening`：十四种内容类型各出现一次 | 示范页和功能测试。由写规则的人写，**不计入评估** |
| `dev/` | `a-creature`、`a-moba`、`a-souls` | 调整规则时看这里 |
| `first_held_out/` | `b-gacha`、`b-shooter`、`b-story` | 第一组保留集。规则 `zh-1` 提交冻结之后计分一次；结果用来改了规则 `zh-2`，所以它现在也算开发资料 |
| `held_out/` | `c-creature`、`c-shooter`、`c-story` | 现在的保留集。规则 `zh-2` 提交冻结之后才计分 |
| `held_out/replies.json` | 三种模型策略对 `c-*` 的 33 个固定回应 | 离线比较策略：`python -m twobyteasr.media.understanding evaluate --strategies segmented` |

除了 `demo/`，每一部都由互不相通的 AI 代理按下面的格式说明写成，写的时候看不到引擎的规则。
看过 `held_out/` 的结果再改规则，它就不再是保留集；那时请换新的资料，并在模块说明里写明。
两组保留集第一次计分的结果都写在 `twobyteasr/media/understanding/README.md`，不会用改过规则之后的分数代替。

合成字幕比真实识别结果干净：没有错字、漏字和重叠说话。这里的分数不能当作真实直播的分数。

## `replies.json`

键是请求内容的哈希，值是 JSON 回应。**这些不是商业模型的输出**：由独立的 AI 代理只看提示词写成，看不到标注。
提示词改动一个字，键就对不上，对应的请求会算作失败，不会悄悄用旧回应。

## 格式

纯文字，一行一句字幕。开头是标头：

    # id: souls-demo
    # title: 一句话的影片标题
    # game: 游戏名
    # genre: souls            creature / gacha_rpg / moba / shooter / souls / story / roguelike / sandbox / talk
    # terms: 灰烬骑士=boss, 小雨=person, 火焰戒指=equipment

正文：

    == 类型 | 关键词1, 关键词2 | 一句话说明这一章
    主播: 字幕文字 {goal:A}
    (1m30s)
    阿杰: 字幕文字

- `== 类型 | 关键词 | 说明` 开始新的一章。类型是 `contract.CONTENT_TYPES` 的键；关键词是好标题会提到的词。
  可以加第四栏 `resumes=3`，表示回到第 3 章的主题。
- `(12s)`、`(3m20s)` 单独一行，是下一句之前的停顿。
- 字幕时间按长度推算，约每秒 5.5 个字。
- `{阶段:A}` 标记目标 A 的关键字幕，阶段是 `contract.PHASES` 的键。
- `{setup:J1}`、`{punch:J1}`、`{callback:J1}` 是笑点的铺垫、笑点和很久以后的回扣。
- `{repeat:R1}` 放在同一段说明每次出现的第一句。

标注只给 `evaluation.py` 用，不会进入分析。读取程序是 `corpus.py`。
