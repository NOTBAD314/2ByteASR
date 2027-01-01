# twobyte-cut-plan：剪輯計畫第 1 版的 Rust 實作

`highlight_engine` 看完一段錄播後會交出一份「剪輯計畫」（`twobyte.cutplan`）；人對它說的「好、不要、改一下邊界」另存一份
（`twobyte.cutdecisions`）。這個 crate 讀這兩份 JSON，算出要剪掉哪些來源時間，再套到現在的片段上。
鎖定規則已收緊，舊版 `highlight_engine/contract.py` 的鎖定案例已同步更新到測試資料（`research/game-highlight-intelligence/vectors/`）。

它不讀檔、不看時間、不留狀態，也沒有 `unsafe`。壞的輸入回傳 `Error`，不會 panic。時間一律是整數毫秒。
不認得的欄位照原樣寫回去；不認得的 `version` 直接拒絕。`check` 會重算 `plan_id`，計畫做好後被改過（邊界、動作、信心、疑慮、字幕）就拒絕。

## 接入只需要五個呼叫

```rust
let plan: Plan = serde_json::from_str(text)?;                         // 1. 讀進來，同時檢查
let mut said = Decisions::new(&plan);
said.decide(&plan, &plan.segments()[3].id, Verdict::Reject, "")?;     // 2. 記下人的決定（take_back 收回）
let spans = cuts(&plan, Some(&said), Take::Accepted)?;                // 3. 要剪的來源時間
let options = Options { lines_now: Some(&now), expect: Some(&seen), decisions: Some(&said) };
let done = apply(&plan, &spans, &clips, options)?;                    // 4. 套到一條軌道，得到新片段、擋下的刀、收據
let back = undo(&done.clips, &done.undo)?;                            // 5. 整批還原
```

另外兩個：`conflicts` 只問「哪些刀套不上」，不改任何東西；`carry_over` 在重做計畫時把人的決定帶過去，
並列出要請人再看一次的：`CaptionsChanged`、`UnknownSegment` 沒有帶過去；`CaptionsMayHaveChanged` 已經帶過去，但字幕改過、
新計畫又切得不一樣，程式無法確定，所以也列出來。

- `decisions` 請一定要傳。傳了，人說要留的地方連 1 毫秒都不會少；不傳，短於 40 毫秒的零頭會被丟掉。
- `expect` 傳使用者看計畫當時的 `clips_hash`，時間軸已經不同就整批拒絕。
- `lines_now` 傳 `lines_now(&plan, &captions)` 的結果；`captions` 是這段錄播**現在的全部字幕**，用來源時間。字幕靠 id 找回自己的小節，
  計畫不認得的（後來才補認的一句）算在它中點落下的小節。改過字的小節會被擋下，其他照剪。

## 短片

`shorts(&plan)` 讀出計畫附帶的短片候選（`notes.clips`），沒有就是空的。一支短片可以由相隔幾分鐘的幾段接成。
`Short::lane(cold_open, &[不要的段落])` 給出一條從 0 開始的新軌道，直接放進新的時間軸；它不會動到原本那條。
短片不在 `plan_id` 的計算範圍內，內容不合規矩時回 `Error`（`clips`），計畫本身仍然可以用。

鎖住的片段必須留在原位。剪點落在鎖定片段上，或剪完會讓後面某個鎖定片段移動，即使它來自另一個素材，`conflicts` 與 `apply` 都會標記 `locked`。最後一個鎖定片段之後的剪點仍可用。已經審閱的整組剪點只要有一刀被鎖擋住，`reviewed_preview` 就拒絕整組。

## 其他軌道用 `holes`，不要用 `cut`

`cut` 是來源時間，而且不含順手拿掉的零頭（短於 40 毫秒）。照 `cut` 去剪音軌，會在那些地方慢幾毫秒，越後面差越多。
`holes` 是這條軌道剪之前的時間、已經合併、總長等於 `cut_ms`。
`research/game-highlight-intelligence/timeline-example/` 用它把 `rust-timeline` 的兩條軌道一起剪好，歷史裡只留一步；
400 組隨機軌道和三份真實計畫都與 `Applied::clips` 逐段相同，還原一次就回到原樣。

## 還原怎麼接

把 `apply` 的結果當成**一個**編輯步驟放進你自己的歷史，平常的 Ctrl+Z 走你的歷史。`Receipt` 是給「還原這次粗剪」按鈕用的：
原樣存起來，按下時把現在的整條軌道交給 `undo`。套用之後任何片段的任何欄位變過（位置、音量、效果都算），它會回
`TimelineChanged`，不會蓋掉後來的修改。片段的順序也要和 `Applied::clips` 一樣。

## 片段要怎麼給

- 一次給**一條軌道**的全部片段。時間軸上互相重疊會回 `TimelineOverlaps`。
- 欄位名稱是 `source_id`、`rate`、`locked`。工程裡叫 `asset_id`、`playback_rate`，鎖在軌道上，要先換好名字。
  漏換 `rate` 時，兩邊長度對不上的片段仍會被當成變速而擋下。
- 切開後，第一段沿用原來的 id，後面是 `id~1`、`id~2`，撞名就往後找。`Clip::extra` 會複製到每一段。

## 它刻意不做的事，和你要決定的事

| 不做 | 你要決定 |
| --- | --- |
| 轉場 | 剪口上原有的轉場要刪、要縮，還是留在哪一邊 |
| 效果、關鍵影格、淡入淡出 | 切開後兩段都帶著同一份；以片段開頭計時的要自己平移 |
| 字幕 | 被剪掉的字幕要刪、後面的要往前移，跨過剪口的要裁還是拆 |
| 和片段連動的音軌、其他軌道 | 照 `Applied::holes`（剪之前的時間軸範圍）從後面往前合起來；哪些軌道要一起動由你決定 |
| 變速片段 | 碰到的刀整刀擋下（`speed_changed`），不會換算 |
| 鎖住的片段 | 內容不動，但前面剪短時位置會往前。整條軌道鎖住就不要呼叫 `apply` |
| 影格對齊 | 結果是毫秒，要不要靠到影格由你決定 |

相鄰的刀會合成一刀。其中幾個小節的字幕變了，`conflicts` 和 `apply` 會在那裡把這一刀拆開：變了的擋下，其餘照剪。
所以 `Applied::cut` 和 `Applied::conflicts` 列的是拆開後的範圍，不一定和你傳進去的一樣。
把邊界拉進隔壁小節時也一樣：隔壁的字幕變了，伸進去的那一截就擋下，`ids` 會列出那個小節，即使沒有人對它做過決定。

## 和 contract.py 不同的地方

結果沒有不同，測試資料全部一致。

只有時機不同：型別已經擋掉的輸入（片段 id 不是文字、時間有小數）在讀進來時就會回 `Error`，不會等到 `apply`。`rows_hash` 裡的小數照
Python 的寫法計算，兩邊的收據可以互相使用。

## 測試

```
cargo test --locked
cargo clippy --all-targets --locked -- -D warnings
cargo fmt --check
python -X utf8 research/game-highlight-intelligence/experiments/make_vectors.py --check
```

target 資料夾請用 `CARGO_TARGET_DIR` 放到原始碼外面。
