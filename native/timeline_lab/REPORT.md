# 時間軸核心驗證：本輪報告

被測版本：Python 正式核心 1.3.3（提交 `4d3ca87`）。日期：2026-12-25 至 12-26（UTC）。

## 結論

- **真正的 Rust 時間軸核心還沒有接上。** 這個倉庫裡沒有它的原始碼，也沒有 2BYTES01 的實作；這份報告的數字都不是對 Rust 核心量的。平台已完成，並以現行 Python 正式核心當作被測對象，證明它找得到真實錯誤。
- 找到 **28 個正式核心的缺陷**：24 個已有補丁，4 個未修復（編號 9、21、22、25）。兩個最嚴重的已修復：切割後按復原會失敗並留下切口（12），刪掉軌道上最後一段聲音會讓命令中途崩潰（13）。
- 長測在「正式核心＋當時已有的補丁」上累計 **2,165,644 次有效變更**（20,470 組序列），超過 1,000,000 次的目標。每找到一個缺陷就修復，再換新種子繼續。最後一輪（K1）在全部 20 個補丁上用新種子跑了 297,000 次，沒有失敗。
- 補丁沒有套進正式程式碼，只放在 [`patches/`](patches)，由你們決定是否採用。

## 尚未連接，因此不能當成證據的部分

| 部分 | 現況 |
|---|---|
| Rust 時間軸核心 | 這個倉庫沒有原始碼。接法見 [`README.md`](README.md)：實作 `TimelineCore`，或寫一個讀寫 JSON 行的小程式 |
| 2BYTES01 | 沒有格式說明或實作。故障注入平台配的是暫代存檔格式，只證明平台有效；現行 JSON 工程檔則用正式程式碼測試 |
| 過期 revision、重複提交、跨工程 | 正式核心沒有這一層，由轉接器提供。這些規則會在接上 Rust 核心時才真正受測 |
| 改變速度的命令 | 正式版有 `playback_rate` 資料，但沒有對應的編輯命令，由轉接器組成 |

## 四層驗證結果

| 層 | 內容 | 結果 |
|---|---|---|
| 1 | 39 種命令逐一測邊界：7,860 個輸入，每個都再做復原、重做與跳回 | 原版：4 種失敗（缺陷 1 兩種、7、8）；修正後：0 種失敗 |
| 2 | 1,000 組以上短序列（tiny，每組 60 次變更） | 7,230 組，433,663 次變更；6 組失敗，均已修復 |
| 3 | 各規模 10,000～100,000 次 | 見下表 |
| 4 | 累計 1,000,000 次 | 2,165,644 次，分 15 個長測完成 |

「有效變更」只計算真的改變工程的提交；拒絕、重複、過期、沒有效果的操作另外計數，不算在內。

| 工程規模 | 序列 | 有效變更 | 沒有改變工程的回答 | 失敗序列（均已修復） |
|---|--:|--:|--:|--:|
| 極小（`tiny`） | 7,230 | 433,663 | 126,761 | 6 |
| 小（`small`） | 7,150 | 1,071,833 | 269,601 | 11 |
| 密集，60～110 句字幕（`dense`） | 5,220 | 626,248 | 155,006 | 2 |
| 中（`medium`） | 240 | 19,200 | 4,111 | 0 |
| 大（`large`） | 560 | 14,000 | 4,200 | 0 |
| 超大（`huge`） | 70 | 700 | 326 | 0 |

大型工程約每秒 1～3 次、超大型約每 7 秒 1 次，所以大型只略多於一萬次，超大型只有 700 次，沒有達到第三層的目標；要補滿只需延長時間。復原、重做與歷史跳轉也會改變工程，所以算在有效變更內，約占 27%。較早的 p、q、r、s 系列長測用來找出前面的缺陷，它們使用舊版平台，次數不計入上表；反例仍保留。

歷來有 192 個序列失敗過，清單在 [`evidence/failed_seeds.csv`](evidence/failed_seeds.csv)。完整保存的原始序列共 133 份（[`evidence/all_failures.tar.xz`](evidence/all_failures.tar.xz)；同一種失敗每輪只完整保存前 3 個）在最終的補丁樹上逐一重播，133 份全部通過。192 個種子也都用現在的產生器重建並重跑，全部通過；但產生器在較早的長測之後改過，所以較早的種子重建出來的序列與當時不同，那部分只能算新的隨機測試。

每種操作的執行次數、拒絕原因、操作兩兩相接的覆蓋率與每個長測的明細在 [`evidence/campaigns.md`](evidence/campaigns.md)。

## 缺陷

「測試」欄是 `regressions/test_studio_core.py` 裡的永久測試（省略開頭的 `test_`）。它們在原版 1.3.3 上失敗，套用對應補丁後通過。

| # | 使用者會遇到什麼 | 補丁 | 測試 |
|--:|---|---|---|
| 12 | **嚴重。** 切割點上另有重疊的獨立聲音時，復原會失敗，切口留在工程裡 | 11 | `a_split_over_other_sound_can_be_undone` |
| 13 | **嚴重。** 刪掉某軌最後一段有聲音的片段，修改已套用後才拋出 IndexError，這一步不在歷史裡 | 12 | `removing_the_last_clip_with_sound_is_one_step_of_the_history` |
| 2 | 復原過文字、時間、移動或手打譯文之後，歷史紀錄打不開較早的狀態（「字段已在历史之外改变」） | 03 | `history_opens_…`（多個） |
| 3 | 把片段移到另一段之後，或在同時開始的聲音旁拆出聲音，歷史無法再往回走 | 01 | `history_opens_after_a_clip_was_moved_past_another`、`history_opens_after_sound_was_released_beside_other_sound` |
| 23 | 中間的軌道因 Q／W 消失後，歷史記的軌道編號是舊的，之後無法跳回 | 01 | `the_history_stays_walkable_after_a_middle_lane_went` |
| 14 | 64 句以上的工程第一次換軌後，歷史打不開 | 03 | `history_opens_after_a_lane_switch_in_a_longer_project` |
| 15 | 跳過一次字幕合併之後，那次跳轉無法復原 | 03 | `going_back_past_a_join_can_be_undone` |
| 26 | 64 句以上的工程拆分一句有譯文的字幕，之後的譯文編輯在歷史中無法再前往 | 17 | `history_opens_past_a_divided_translated_caption_in_a_longer_project` |
| 1 | 採用聽校建議後沒有歷史節點，之後在歷史中跳轉會悄悄漏掉它 | 02 | `going_back_in_history_restores_an_adopted_correction` |
| 11 | 波紋刪除後，剩下的半句可能得到另一句（已被刪除）的譯文；64 句以上走另一條程式路徑，也有同樣問題 | 09 | `a_ripple_cut_never_gives_a_caption_the_translation_of_another`（兩個） |
| 10 | 合併曾經交換過先後的字幕，逐字時間全部遺失 | 08 | `joining_captions_that_changed_places_keeps_their_word_times` |
| 17 | 非 1 倍速片段每拉一次邊緣就偏一點；拉過自己的尾端會差 7 毫秒；兩端同時外拉會差 1 毫秒 | 20 | `a_fast_clip_pulled_past_its_own_end…`、`pulling_both_edges_at_once…` 等 |
| 19 | 非 1 倍速片段多次切割後，畫面累積漂移 1～3 毫秒 | 20 | `a_ripple_cut_of_a_clip_at_another_speed_leaves_no_hole_and_no_overlap` 等 |
| 4 | 存檔時主影片長度被拉長到時間軸結尾，片段因此可以拉到檔案之外 | 04 | `saving_does_not_stretch_the_main_file` |
| 5 | 換成較短的檔案後再貼上，片段超出檔案結尾 | 05 | `paste_does_not_go_past_the_end_of_a_replaced_file` |
| 6 | 拆出聲音會改動已鎖定的聲音軌 | 06 | `detaching_sound_leaves_a_locked_sound_lane_alone` |
| 7 | 更換來源會改動已鎖定的軌 | 07 | `replacing_a_file_leaves_a_locked_lane_alone` |
| 16 | 鎖定軌上有兩段同時開始的聲音時，任何複製都被拒絕 | 13 | `copying_beside_a_locked_lane_with_two_sounds_starting_together` |
| 18 | 軌道最後一段聲音或畫面消失時，音量關鍵幀跟著消失，或軌道順序改變 | 14 | `volume_keys_…`、`removing_the_last_volume_key…` 等 |
| 20 | 解鎖只有無聲畫面的空聲音軌會拋出 StopIteration | 15 | `unlocking_an_empty_sound_lane_is_one_step_of_the_history` |
| 24 | 譯文拆成三段、其中一段原文只有標點時，合併另外兩段會讓尾端出現兩次 | 16 | `joining_two_of_three_pieces_repeats_no_translation`、`joining_pieces_leaves_out_what_another_caption_has_taken` |
| 28 | 手動清空譯文的字幕拆分後，後半句失去「已清空」的保護，下一次機器翻譯會把它填回去（合併與波紋切斷則會保留） | 19 | `a_translation_a_person_took_away_stays_away_in_both_halves` |
| 27 | 剪下某軌的聲音後再貼回，重建的聲音軌仍寫著屬於原本的畫面軌，但兩者已不成對；之後清空任一條時會留下空軌，畫面軌還會多出一條聲音軌 | 18 | `a_sound_lane_that_came_back_with_a_paste_goes_when_it_is_emptied_again`、`a_picture_lane_goes_although_sound_was_pasted_on_its_former_sound_lane` |
| 8 | 背景翻譯或聽校晚到時，會寫進已經鎖定的說話人字幕。**是否採用是產品決定** | 10 | `an_arriving_translation_leaves_locked_captions_alone`、`an_adopted_correction_leaves_locked_captions_alone` |

### 未修復

| # | 問題 | 為什麼沒修 |
|--:|---|---|
| 9 | 手動改過的字幕經過拆分、合併、複製或波紋切斷後，新字幕失去「手動文字」保護，之後的重新辨識可能覆蓋它 | 需要先決定合併後算誰的。4 個回歸測試刻意保持失敗：`…stay_protected`、`…stays_protected` |
| 21 | 自動存檔內容損壞但旁邊的狀態檔較新時，仍被列為可復原的候選 | 開啟時會報錯，不會遺失資料；測試 `a_damaged_automatic_save_is_not_offered` 保持失敗 |
| 22 | 兩個程式在極短的同一瞬間存檔時，較早那次會無聲消失 | 需要作業系統層級的檔案鎖或交換式改名。測試 `another_program_that_saves_meanwhile_is_never_lost` 保持失敗 |
| 25 | 相鄰的兩個字先後改過後，逐字時間合併成一段；拆分時間與文字不合的字幕再改字時，部分逐字時間會消失 | 影響小，且牽涉整套重新對齊規則。測試 `neighbouring_words_changed_one_after_the_other_keep_a_time_each` 保持失敗 |

### 觀察到、沒有列為缺陷

- 單獨移動聯動的聲音會產生一個沒有效果的復原步驟。
- 換軌命令收到不存在的軌道 ID 時拋出 KeyError，不是可讀的錯誤。
- 逐字重新對齊後，存下來的英文字變成小寫（顯示文字不受影響）。
- JSON 工程檔沒有校驗碼，存檔後也沒有同步目錄；斷電後靠上一份存檔復原。
- 每次編輯的成本隨歷史長度成長：中型工程每秒約 10 次變更，大型約 1 次，超大型約每 7 秒 1 次（含平台的檢查）。

另外有 19 項行為模型照正式版處理，但看起來可疑，需要負責人決定；見 [`CONTRACT.md`](CONTRACT.md) 第 7 節。

## 反例

50 個在原版上會失敗的反例，連同原始序列與縮短版放在 [`evidence/counterexamples/`](evidence/counterexamples/README.md)，並標明由哪一個補丁修復。原始序列中位數 67 步，縮短後中位數 5 步。少數依賴隨機 ID 或多個缺陷相疊的反例縮得不多，它們都另有確定會重現的最小回歸測試。補丁 07 的缺陷由邊界測試找到，沒有隨機反例。未修復缺陷的反例在 [`evidence/unfixed/`](evidence/unfixed/README.md)。

## 2BYTES01 與存檔故障

| 對象 | 結果 |
|---|---|
| 暫代存檔格式，全部故障（截斷、缺頁、索引損壞、版本不符、附件缺失、磁碟不足、雙寫入、舊版寫新版、快取過舊、每一步中斷） | 8,338 次實驗，0 條規則被違反 |
| 故意放進 14 種存檔錯誤 | 14 種全部被抓到 |
| 現行 JSON 存檔，用正式程式碼在每一個檔案步驟中斷、塞滿磁碟、同時存檔、損壞檔案（48 個測試） | 42 個通過，6 個失敗（缺陷 21、22 各在 3 種目錄配置下） |
| 故意破壞正式存檔程式的 6 種方式 | 6 種全部被抓到 |

所有故障測試都在暫存目錄的複本上執行，沒有開啟任何真實工程。

## 平台本身可信嗎

- **獨立代理審查**參考模型：找到 7 條錯誤規則與 12 個比對或覆蓋漏洞。錯誤規則與會放過真實錯誤的漏洞（H1～H7、H10、H11）已修正；兩項仍在：捨入造成歧義的變速編輯不送出（次數列在 `campaigns.md`），以及少數從未產生的參數組合只由邊界測試涵蓋。審查也指出 10 項可疑的正式版行為，列在 `CONTRACT.md`。
- **56 種故意放入的錯誤**全部被抓到；關掉模型、只靠不變條件，也抓到全部 56 種。
- 模型只有在「復原用完整快照、聯動聲音不另存位置、來源時間用精確分數」這三方面與正式版完全獨立。Q／W 的目標排序、逐字分組、軌道去留與換檔後拉長這幾條規則，是照正式版的行為寫的；兩邊一致不能證明規則本身正確。
- 參考模型的錯也會被長測找出來：保存的 72 個縮減反例中，16 個後來判定是平台或模型的問題，不是核心的缺陷。

## 補丁對專案原有測試的影響

專案的 2,117 個測試檔全部在兩棵樹上逐檔執行（逐檔結果在 [`evidence/repo_tests.csv`](evidence/repo_tests.csv)）：原版 19,294 個通過、1,980 個失敗；套用全部補丁後 19,294 個通過、1,980 個失敗。

原版的失敗在這個環境原本就有，原因很雜：缺少 `av` 等套件、缺少隨附的 FFmpeg／FFprobe、倉庫裡沒有的檔案、只支援 Windows 的功能等；沒有逐一查明。

兩棵樹有出入的只有 4 個測試，都不穩定，與補丁無關：

- 只在補丁樹失敗的 2 個：一個在存檔時間剛好跨秒時失敗，一個是 16.7 毫秒的繪製門檻。單獨重跑時，兩棵樹都會偶爾失敗。
- 只在原版失敗的 2 個：單獨重跑 12 次，兩棵樹都全部通過。

沒有完整比較的部分：149 個檔案載入時就出錯（多為缺少 `av`），39 個中途當掉（例如 `test_studio_ui`、`test_p74_media_pool_ui`），8 個逾時。兩棵樹都是同一批檔案；出錯、當掉或逾時之後的測試沒有執行到。

沒有修改、跳過或刪除任何既有測試。過程中我自己的補丁曾弄壞 4 個既有測試，處理方式是改補丁，不是改測試。

## 給 Codex

補丁針對 `4d3ca87` 製作，依編號順序套用。補丁 10 是產品決定，可以略過（其餘 19 個仍能套用，只有它自己的 2 個測試會失敗）：

```bash
git apply --index native/timeline_lab/patches/*.patch
```

若目前分支沒有 `patches/`，先從這個分支取出：

```bash
git fetch origin claude/rust-property-testing && git checkout FETCH_HEAD -- native/timeline_lab
```

驗證回歸測試，預期只剩未修復缺陷的 5 個失敗（缺陷 9 有 4 個，缺陷 25 有 1 個）：

```bash
python3 -m pytest native/timeline_lab/regressions/test_studio_core.py -q
```

重播反例，49 個應全部顯示 `holds`（第 50 個檔案較大，以 `.xz` 壓縮存放，要重播請先解壓縮）：

```bash
cd native/timeline_lab && cargo build --release && TIMELINE_LAB_KNOWN=adjacent_replaced_words,manual_mark_lost_when_captions_divide_or_join target/release/timeline-lab replay evidence/counterexamples/*.min.json
```

再跑一輪新的隨機測試：

```bash
TIMELINE_LAB_KNOWN=adjacent_replaced_words,manual_mark_lost_when_captions_divide_or_join target/release/timeline-lab run --out runs/check --changes 100000 --seed 12345 --workers 3
```

## 給 Rust 核心的建議

1. 來源時間保留精確值（有理數或「起點＋速度」），只在輸出時捨入一次。缺陷 17、19 都來自反覆捨入。
2. 歷史只記錄使用者改變的內容；計數器、觀察時間、空容器不要進入歷史比對。缺陷 2、14、15 都是這個原因。反過來，寫進歷史的欄位清單要由命令自動產生，不要手動列出；缺陷 26 就是漏列一欄。
3. 不要為大型工程另寫一條編輯路徑；若必須，讓兩條路徑跑同一組測試。缺陷 14、26 與缺陷 11 的一部分只在 64 句以上才出現。
4. 命令先完整算出結果，再一次提交。缺陷 13、20 是套用後才失敗。
5. 存檔發布時用檔案鎖或原子交換，避免缺陷 22。

## 沒有涵蓋的範圍

- 畫面、播放、匯出與真正的視窗操作；測試直接呼叫核心命令，不經過滑鼠與鍵盤。
- 真正斷電。中斷是以「在某個檔案步驟停止」模擬的。
- 舊字幕資料路徑（legacy）只做了較少的測試：用 `TIMELINE_LAB_CAPTIONS=legacy` 跑了 LG 一輪，60,893 次有效變更，1 個失敗（缺陷 2 的變體，已修復）。
- 行覆蓋率見 [`evidence/coverage.md`](evidence/coverage.md)：直接負責時間軸編輯的模組多在 70%～100%，但 `studio_commands.py`、`studio_project.py` 約 48%，譯文模組 40%，媒體池 35%。沒有執行到的行沒有被本輪驗證；這些檔案也包含界面、匯入與服務呼叫等本輪沒有驅動的功能。
