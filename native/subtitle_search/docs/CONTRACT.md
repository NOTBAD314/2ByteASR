# 查詢契約 `subtitle-search/1`

給要接搜尋核心的程式（Studio、審片台、素材庫、AI 工具）。同一份 JSON 有三種走法，內容完全相同：

| 走法 | 進入點 |
| --- | --- |
| 行程：一行一個 JSON | `subsearch serve [--index 檔案]`，Python 端用 `bridge/subtitle_search.py` |
| Rust 直接呼叫 | `ss_core::Engine`（型別就是這份契約，見最後一節） |
| 網頁 | `crates/ss-wasm`，`demo/page.html` 有範例 |

## 三條不能破的規則

1. **工程才是資料的正本，索引只是快取。** 引擎不寫工程檔、不改文字。索引壞了、舊了、不見了，丟掉重建就好。
2. **過期的索引不給結果。** 宿主每次帶上自己手上的版本（`expect`）；對不上就回 `status: "stale"`，結果是空的。
3. **模糊的結果只能看，不能直接改。** 取代分兩步：先列出真正會改的原文（`plan`），人勾選後再用工程現在的文字核對一次（`finish`）。

不認得的欄位一律拒絕，不會默默忽略：漏掉一個條件，結果就是錯的。

## 一行的樣子

```json
{"id": 7, "do": "search", "query": {"find": {"kind": "text", "text": "迪莫", "match": "smart"}, "expect": [{"project_id": "p1", "epoch": "a3f…", "revision": 42}]}}
```

回答是 `{"id": 7, "ok": …}` 或 `{"id": 7, "error": "…"}`，順序和要求相同。`do` 有：

| `do` | 其他欄位 | 作用 |
| --- | --- | --- |
| `hello` | | 契約版本、索引裡有哪些工程的哪一版 |
| `update` | `update` | 告訴索引工程現在的樣子 |
| `search` | `query` | 查詢 |
| `ask` | `question`、`moment`、`limit` | 把一句話讀成查詢並執行；回 `understood`（怎麼理解的）和 `answer` |
| `plan`、`finish` | 見「取代」 | 取代的兩步 |
| `glossary` | `rows` | 換詞庫，不必重建索引 |
| `stats`、`compact`、`save` | `save` 要 `path` | 大小、壓緊、存檔 |
| `cancel` | `target`：要取消的 `id` | 沒有自己的回答；被取消的那題回 `status: "cancelled"` |

## 讓索引跟上工程

```json
{"op": "reconcile", "project": {"project_id": "p1", "epoch": "a3f…", "revision": 42, "speakers": [{"id": "S01", "name": "兔白"}], "events": []}, "rows": [ … ]}
{"op": "apply", "project_id": "p1", "epoch": "a3f…", "base_revision": 42, "revision": 43, "changes": [ … ]}
{"op": "drop", "project_id": "p1"}
```

- `reconcile` 送整個工程。引擎逐條比對，**文字沒變的不重建索引**。第一次開啟、`apply` 被拒、或不確定時用它。
- `apply` 送差異。`base_revision` 不等於索引現在的版本就回 `out_of_sync`，什麼都沒套用；這時送 `reconcile`。
- 一批 `changes` 要嘛全部套用，要嘛全部不套用（`invalid`，附原因）。
- `epoch` 是「這一次開啟」的代號。Studio 的 runtime revision 每次開工程都重新數，只比數字會把兩次開啟搞混。

| `changes` 裡的 `op` | 說明 |
| --- | --- |
| `put` `row` | 新增，或換掉同一個 key 的那條 |
| `remove` `key` | |
| `retime` `key` `start_ms` `end_ms` | 只改時間，不碰文字索引 |
| `shift` `delta_ms` [`from_ms`] [`speaker_id`] | 整片、某一刻之後、或某位說話人整批平移 |
| `protect` `key` `protect` | 換掉保護標記 |
| `events`、`speakers` | 整份換掉 |

一條 `row`：`cue_id`、`text`、`start_ms`、`end_ms` 必填；`speaker_id`、`layer`（`original`/`translation`）、`storage`（`cue`/`translation`）、`language`、`track_id`、`source`、`protect` 選填。這些欄位和 Studio 的 `TextTarget`／`iter_text_entries` 一一對應，key 也相同：原文是 cue ID，譯文是 `translation:["cue","語言","軌道"]`。`bridge/studio_rows.py` 就是從那裡列出來的。

`protect` 可以是 `locked`、`speaker_locked`、`confirmed`、`manual`、`special`。不認得的保護名稱會被拒絕，不會當成沒有保護。

## 查詢

```json
{"find": 條件, "scope": {}, "order": "time", "limit": 200, "cursor": null, "expect": [], "stale": "refuse"}
```

`scope` 可以限制 `projects`、`layers`、`languages`、`speakers`（ID）、`tracks`、`sources`、`keys`、`from_ms`、`to_ms`。`order` 是 `time` 或 `relevance`。`stale: "report"` 表示明知過期也要看，工程會標成 `stale`。

### 找文字

`{"kind": "text", "text": "…", "match": "smart", "case_sensitive": false, "whole_word": false, "across_captions": true}`

`match` 可以是預設組合，也可以自己列層次 `["exact","homophone"]`。層次名稱：`exact`、`case`、`fold`、`number`、`alias`、`known_error`、`pinyin`、`homophone`、`initials`、`near_sound`、`asr`、`fuzzy`。給文字條件其他層次會被拒絕（`meaning` 是保留名稱，引擎目前不會給出這一層）。預設組合：

| 組合 | 包含 |
| --- | --- |
| `exact` | 一模一樣 |
| `studio` | 加上不分大小寫（現在 Studio 查找的行為） |
| `find` | 加上繁簡、全半形、空白標點、數字寫法。**Ctrl+F 建議用這個** |
| `smart` | 加上別名、已知錯字、拼音、首字母、同音、近音、易聽錯；完全找不到才給差幾個字的結果 |
| `all` | 所有層次都給，雜訊多 |

`{"kind": "regex", "pattern": "…", "case_sensitive": false, "any_script": false}`：一般語法是線性時間；用到反向引用或前後查看時改用會回溯的引擎，太久會停下來並在 `notes` 說明。

### 組合條件

| `kind` | 欄位 | 意思 |
| --- | --- | --- |
| `category` | `category` | 詞庫裡某一類的任何名字，例如 `skill` |
| `speech` | | 任何一條字幕，用來搭配說話人和時間 |
| `sound` | `kinds`、`confirmed_only`、`written` | 聲音事件；`written` 也算寫出來的「哈哈哈」「[笑声]」 |
| `all` | `of`、`within_ms`、`speaker` | 都要有；給 `within_ms` 就是「相距多久以內」 |
| `any`、`without` | `of`；`of`、`not`、`within_ms` | 任一；有這個但沒有那個 |
| `then` | `first`、`next`、`within_ms`、`speaker` | 一件事之後緊接另一件 |
| `pick` | `of`、`nth`、`per` | 第幾次；負數從後面數 |
| `near` | `of`、`project_id`、`at_ms`、`side`、`within_ms` | 某一刻的前面、後面或附近，近的先列 |
| `by` | `of`、`speakers`、`not_speakers` | 誰說的 |
| `introduction` | `of` | 第一次提到、第一次介紹 |
| `repeats` | `by`、`min_length`、`min_count` | 重複的句子（`text` 或 `sound`） |
| `similar` | `text` 或 `project_id`＋`key`、`min_score` | 相似句 |

`speaker` 是 `any`、`same`、`different`。條件可以一層套一層。

要接語意模型時，讓模型先選出最像的字幕，再把 key 放進 `scope.keys`，其餘條件照常組合。

「某人說完後其他人立刻笑」：

```json
{"kind": "then", "first": {"kind": "by", "of": {"kind": "speech"}, "speakers": ["S01"]}, "next": {"kind": "sound", "kinds": ["laugh"]}, "within_ms": 3000, "speaker": "different"}
```

聲音事件本身沒有說話人，所以這種結果會帶 `notes`，說明不確定是誰在笑。

### 一句話

`{"do": "ask", "question": "刚刚那个技能", "moment": {"project_id": "p1", "at_ms": 754000, "key": null, "scope": {}}}`

`understood` 有 `query`（可以存起來、可以改）、`explain`（用中文說明怎麼理解）和 `sure`。`sure: false` 表示沒看懂句型，只照關鍵詞找，介面應該照實說。這一步是規則，不是語言模型，同一句話永遠得到同一個查詢。

## 回答

```json
{"contract": "subtitle-search/1", "status": "ok", "projects": [{"project_id": "p1", "epoch": "a3f…", "revision": 42, "state": "current"}],
 "generation": 9, "total": 9, "places": 12, "levels": {"exact": 8, "known_error": 1},
 "results": [{"project_id": "p1", "start_ms": 24000, "end_ms": 26400, "level": "known_error", "score": 0.9,
   "captions": [{"key": "dimo_err", "cue_id": "dimo_err", "text": "底墨现在是十五级", "protect": [], "…": "…",
     "spans": [{"chars": [0, 2], "utf16": [0, 2], "text": "底墨", "level": "known_error", "part": 0, "via": {"term": "迪莫", "name": "底墨"}, "estimated_ms": [24000, 24600]}]}]}],
 "cursor": "9-5c1f-c8", "notes": [], "elapsed_us": 140}
```

- `status`：`ok`、`stale`、`cursor_expired`、`cancelled`、`invalid`。只有 `ok` 有結果。
- `total` 數結果（一條字幕算一個），`places` 數標出來的位置。
- `spans.chars` 是**原文**的字元範圍（和 Python 字串一樣數），`utf16` 給 Qt 和 JavaScript。`text` 就是那裡真正的字。
- `estimated_ms` 是照字的位置估的，**不是**逐字時間，只能拿來跳轉。
- `cursor` 只在索引沒變時有效。變了就回 `cursor_expired`，從第一頁重來，避免漏掉或重複。
- `notes` 說明少給了什麼，例如 `everyday_words_left_out: 没有×1242`（「猫又」可能聽成「没有」，但到處都是的「没有」就只是没有）。介面應該讓人看得到。

## 取代

```json
{"do": "plan", "ask": {"find": {"kind": "text", "text": "迪莫", "match": "smart"}, "replacement": "迪摩", "expect": [ … ]}}
```

`expect` 必填，而且要和索引一致；沒列在 `expect` 裡的工程碰不到。回答：

- `surfaces`：每一種**真正會被改的原文**一行，例如「迪莫」4 處、「底墨」1 處。只有完全照查詢寫的字（以及不分大小寫）會是 `selected: true`；同音、錯字、模糊、數字寫法都要人自己勾。`blocked: true` 是詞庫裡人工禁止過的改法。
- `rows`：每條字幕的全文和會動的字元範圍。
- `skipped`：不會動的地方和理由：`locked`、`speaker_locked`、`confirmed`、`manual`、`special`、`inside_markup`（ASS 標籤、`$公式$`）、`across_captions`、`would_be_empty`。

```json
{"do": "finish", "plan": 剛才的整份, "confirm": {"plan_id": "…", "surfaces": ["迪莫"], "except": [], "partial": false}, "current": [{"project_id": "p1", "key": "dimo1", "text": "…", "protect": []}]}
```

`current` 是**宿主當場從工程讀出來的**文字和保護狀態。`protect` 必填：忘了給會被拒絕，不會當成沒有保護。回答的 `values` 每條附 `before` 和 `after`，由宿主自己的指令寫入（Studio 是 `submit_text_changes`，那裡會再核對一次並進復原）。

只要有一條在這中間被改過或刪掉，整批都不改；`partial: true` 才會跳過那幾條、改其餘的。`plan_id` 是整份內容的雜湊，改過的計畫或別份計畫的確認都會被拒絕。

## 給 Studio 的接法建議

Studio 現在的接法在 `twobyteasr/studio/caption_search.py`：每次查詢前比對兩份凍結的字幕，只送有變的。要跟著每次編輯更新時，`bridge/studio_rows.py` 的 `ProjectFeed` 就是完整流程，`bridge/test_bridge.py` 用真的 `SubtitleStudioPage` 跑過：

1. 開工程：`reconcile()`，之後 `state_for(project).subscribe(feed.edited)`。`StateDelta.affected_cue_ids` 剛好說明要重列哪些字幕；版本不連續時自動改成整份比對。
2. 每次查詢帶 `feed.expect()`。收到 `stale` 就補更新再問一次，不要顯示舊結果。
3. 打下一個字時 `cancel` 上一題。
4. 取代走 `plan` → 人勾選 → `finish(…, feed.current(plan))` → `submit_text_changes`。

## Rust 介面

```rust
let engine = Engine::open(path, glossary).unwrap_or_else(|_| Engine::new(Index::new(), glossary));
engine.update(Update::Reconcile { project, rows });                  // -> Applied
let answer = engine.search(&Query::text("迪莫", Preset::Smart), Some(&cancel));   // &self，可以多執行緒同時查
let plan = engine.plan(&ask, None);
let done = replace::finish(&plan, &confirm, |project, key| host.read(project, key));
engine.compact();                                                     // 在旁邊壓緊，只有交換那一下要等
```

要併進 `native/twobyte_engine` 時，建議加一個很薄的 PyO3 crate，只包這幾個方法，參數和回答直接用 JSON 字串（或 `pythonize`），並在 `search`、`update`、`compact` 外面放開 GIL（`py.detach`）。這樣網頁、行程和 Python 三邊用的是同一份契約，不會各自長出不同的欄位。`ss-core` 沒有 `unsafe`，也沒有網路或檔案以外的系統相依；不要平行運算時關掉 `parallel` 功能即可。

版本規則：只加欄位時仍是 `/1`；改變既有欄位的意思就換 `/2`，舊的查詢會得到明確的錯誤，不會默默給出不同的結果。
