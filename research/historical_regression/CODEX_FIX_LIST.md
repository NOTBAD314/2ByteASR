# 給 Codex 的優先修復清單

每一項都在 1.3.3（`4d3ca878`）重現過。編號對應 [defects.json](data/defects.json)，成因與證據見 [REPORT.md](REPORT.md)。
補丁都**沒有套用**，只在 Linux、無視窗環境測過；套用後請在 Windows 主環境再跑一次。

## 目前狀態（2026-12-27 21:40 UTC，main `d0267256`）

1.3.3 仍開著的 27 個裡，D7 已由 [NOTBAD314/2ByteASR#68](https://github.com/NOTBAD314/2ByteASR/pull/68) 在 main 修好；**其餘 26 個都有開著的修復 PR，請不要重做**，這份清單下面的「修法」留作審查對照。

| 項目 | PR | 使用者會遇到的問題 |
|---|---|---|
| R5 | [NOTBAD314/2ByteASR#86](https://github.com/NOTBAD314/2ByteASR/pull/86) | 1.3.1 以前的版本打不開新工程；真的用了英文字型的工程仍打不開，這是使用者的決定 |
| D1 | [NOTBAD314/2ByteASR#92](https://github.com/NOTBAD314/2ByteASR/pull/92) | 口語數字寫錯 |
| R7、D2 | [NOTBAD314/2ByteASR#98](https://github.com/NOTBAD314/2ByteASR/pull/98) | 刪掉或切開有聲音的片段後不能復原 |
| R6 | [NOTBAD314/2ByteASR#72](https://github.com/NOTBAD314/2ByteASR/pull/72) | 波紋刪除後譯文配錯字幕 |
| R4 | [NOTBAD314/2ByteASR#90](https://github.com/NOTBAD314/2ByteASR/pull/90) | AI 樣式的動效被換成內建彈出 |
| D3 | [NOTBAD314/2ByteASR#94](https://github.com/NOTBAD314/2ByteASR/pull/94) | 復原後歷史打不開較早的狀態；疊在 59 上 |
| R10 | [NOTBAD314/2ByteASR#59](https://github.com/NOTBAD314/2ByteASR/pull/59) | 長工程拆分字幕後歷史退不回去 |
| R3 | [NOTBAD314/2ByteASR#95](https://github.com/NOTBAD314/2ByteASR/pull/95) | Docker／Linux 容器無法啟動 |
| P1 | [NOTBAD314/2ByteASR#97](https://github.com/NOTBAD314/2ByteASR/pull/97) | 檔案被短暫占用就失敗 |
| D8 | [NOTBAD314/2ByteASR#93](https://github.com/NOTBAD314/2ByteASR/pull/93) | 清空的譯文被填回、重複譯文 |
| R12 | [NOTBAD314/2ByteASR#102](https://github.com/NOTBAD314/2ByteASR/pull/102) | 遮罩追蹤的結果一閃就沒 |
| R13 | [NOTBAD314/2ByteASR#108](https://github.com/NOTBAD314/2ByteASR/pull/108) | 當掉兩次後「不保存」又帶回更早那份 |
| D4 | [NOTBAD314/2ByteASR#96](https://github.com/NOTBAD314/2ByteASR/pull/96) | 晚到的結果寫進鎖定的字幕 |
| D5 | [NOTBAD314/2ByteASR#99](https://github.com/NOTBAD314/2ByteASR/pull/99) | 「手動文字」保護遺失 |
| R14 | [NOTBAD314/2ByteASR#91](https://github.com/NOTBAD314/2ByteASR/pull/91) | 兩種譯名都沒用到也不提醒 |
| R8、D10 | [NOTBAD314/2ByteASR#103](https://github.com/NOTBAD314/2ByteASR/pull/103) | 鎖定的軌被改動 |
| R9 | [NOTBAD314/2ByteASR#104](https://github.com/NOTBAD314/2ByteASR/pull/104) | 音量關鍵幀跟著最後一段畫面消失 |
| D6 | [NOTBAD314/2ByteASR#107](https://github.com/NOTBAD314/2ByteASR/pull/107) | 變速片段修剪後漂移 |
| D9 | [NOTBAD314/2ByteASR#105](https://github.com/NOTBAD314/2ByteASR/pull/105) | 合併後逐字時間遺失；**只修前一種** |
| D11 | [NOTBAD314/2ByteASR#106](https://github.com/NOTBAD314/2ByteASR/pull/106) | 貼上、複製與空軌的邊界 |
| R11、S1、S2 | [NOTBAD314/2ByteASR#100](https://github.com/NOTBAD314/2ByteASR/pull/100) | 對話裡一直推；兩處重複定義 |
| P2 | [NOTBAD314/2ByteASR#101](https://github.com/NOTBAD314/2ByteASR/pull/101) | 字幕交界處留下空白 |

驗證方式：全部反例在 `d0267256` 上跑一次，在每個 PR 的最新提交上跑一次，再把這 22 個 PR 一起合到 `d0267256` 上跑一次。逐項數字與測試時的提交在 [main_status.csv](data/main_status.csv)。全部合在一起時沒有任何反例從通過變成失敗，還剩兩個沒過：

- **D9 的後一種**：相鄰兩個字先後各改一次，逐字時間仍會遺失。[NOTBAD314/2ByteASR#105](https://github.com/NOTBAD314/2ByteASR/pull/105) 寫明還沒有好的作法，**這是目前唯一沒有人修的行為**。
- **D3 的一個反例**（`test_going_back_past_a_join_can_be_undone`）：只差內部的重繪計數 `appearance_generation`，文字、時間與其他欄位都相同。每次復原、重做本來就會讓這個數字增加，所以推定不影響使用者；反例維持原樣，不為了通過而改。

單獨看時，[NOTBAD314/2ByteASR#94](https://github.com/NOTBAD314/2ByteASR/pull/94) 過 D3 的 16／20，另外 3 個要等 [NOTBAD314/2ByteASR#98](https://github.com/NOTBAD314/2ByteASR/pull/98)、[NOTBAD314/2ByteASR#104](https://github.com/NOTBAD314/2ByteASR/pull/104)、[NOTBAD314/2ByteASR#106](https://github.com/NOTBAD314/2ByteASR/pull/106)；[NOTBAD314/2ByteASR#106](https://github.com/NOTBAD314/2ByteASR/pull/106) 過 D11 的 5／6，另外 1 個要等 [NOTBAD314/2ByteASR#94](https://github.com/NOTBAD314/2ByteASR/pull/94)。

合併時要知道：

- **[NOTBAD314/2ByteASR#59](https://github.com/NOTBAD314/2ByteASR/pull/59) 要在 [NOTBAD314/2ByteASR#94](https://github.com/NOTBAD314/2ByteASR/pull/94) 之前合併。** 兩個目前都和 main 衝突，只卡在 `tests/test_history_returns_to_every_step.py`：main 那份把幾項標成已知缺陷（`xfail`），修好後標記要拿掉。
- **R6 建議用 [NOTBAD314/2ByteASR#72](https://github.com/NOTBAD314/2ByteASR/pull/72)**：它能直接合進 main。[NOTBAD314/2ByteASR#70](https://github.com/NOTBAD314/2ByteASR/pull/70) 也能修好 R6，但目前和 main 有多處衝突。
- 實際合過的順序：86、90～93、95～108、94（含 59）、72。除了上面那一個測試檔，沒有文字衝突。
- **既有測試**：22 個 PR 裡只有 [NOTBAD314/2ByteASR#72](https://github.com/NOTBAD314/2ByteASR/pull/72) 改到既有測試檔，內容是拿掉兩個已修好的「已知缺陷」標記，斷言沒有改。全部合在一起時，main 上其他嚴格的已知缺陷標記（`strict=True`，共 9 個檔）沒有一個因為缺陷修好而變紅。
- 重播只在 Linux 執行，合併後請在 Windows 主環境再跑一次。

開始前：

1. 不要為了通過測試而修改測試。`replay/cases/` 裡的案例描述正確行為，修好就會通過。
2. 每修一項，先跑該項的重現指令，再用影響分析選測試：

```bash
python research/historical_regression/impact/impact.py --tests-out run.txt
```

```bash
python -m pytest -q @run.txt
```

3. 重現指令的共用格式如下，把案例檔名換掉即可；`HEAD` 是目前已提交的程式。`case_editing_core.py` 有 70 個反例，用 `-k` 只跑其中幾個；它有一個 `--stub-missing`，讓舊版沒有的函式略過而不是整檔失敗。

```bash
python research/historical_regression/replay/replay.py --cases research/historical_regression/replay/cases/case_number_values.py --versions 1.3.3,HEAD
```

```bash
python research/historical_regression/replay/replay.py --cases research/historical_regression/replay/cases/case_editing_core.py --stub-missing -k "ripple_cut_never_gives" --versions 0.9.3,0.9.4,HEAD
```

時間軸相關的補丁來自 [NOTBAD314/2ByteASR#29](https://github.com/NOTBAD314/2ByteASR/pull/29)，已經合併進 main，在 `native/timeline_lab/patches/`，下表簡稱「時間軸補丁」。

## 第一優先：會產生錯誤內容、打不開工程或不能復原

| 順序 | 項目 | 使用者會遇到什麼 | 修法 | 重現 |
|--:|---|---|---|---|
| 1 | **R5** | 1.3.2 起存的工程，1.3.1 以前的版本全部打不開；使用者退回舊版就讀不到自己的檔案 | 沒有設定拉丁字型時不寫 `latin_font_family`。`SubtitleProject.to_dict`、擁有權版本的 payload 與 `RenderStyleDTO.to_dict` 三處必須一致，否則自動存檔的指紋會不同。參考 [patches/01](patches/01-older-program-opens.patch) | `case_older_program_opens.py` |
| 2 | **D1** | 「三千五」變 3005、「二百五」變 205、「一万二」變 10002、「三点一刻」變 3.1刻；阿拉伯數字預設開啟，直接出現在字幕裡 | 單位後直接接一個數字時，該數字算下一級單位；`零` 隔開時不變；時刻加入「刻」。規則版本要加一，否則舊快取會留著錯的結果。參考 [patches/03](patches/03-spoken-numbers.patch) | `case_number_values.py` |
| 3 | **R7** | 刪掉某軌最後一段有聲音的片段會拋 IndexError；修改已套用卻不在歷史裡 | 時間軸補丁 12 | `case_editing_core.py -k removing_the_last_clip_with_sound` |
| 4 | **D2** | 切割點上另有重疊的獨立聲音時，復原失敗，切口留在工程裡 | 時間軸補丁 11 | `case_editing_core.py -k split_over_other_sound` |
| 5 | **R6** | 波紋刪除後，剩下的字幕得到另一句的譯文 | 時間軸補丁 09 | `case_editing_core.py -k ripple_cut_never_gives` |
| 6 | **R4** | 套用 AI 圖形樣式後，預覽與匯出播的是內建彈出，不是卡片上看到的動效 | 恢復 0.8.0 的 `authored_motion_tracks` 與 `overrides_style_motion`。參考 [patches/02](patches/02-ai-graph-motion.patch) | `case_graph_motion.py` |
| 7 | **D3** | 復原過文字、時間、移動或手打譯文後，歷史打不開較早的狀態 | 時間軸補丁 01、02、03 | `case_editing_core.py -k "history or going_back_past or same_switch"` |

## 第二優先：保護失效、最後一步失敗、長時間累積的誤差

| 項目 | 使用者會遇到什麼 | 修法 | 重現 |
|---|---|---|---|
| **P1** | 防毒或同步軟體短暫占用檔案時，匯出字幕、詞庫、辨識歷史與辨識結果立刻失敗；工程檔不會 | 產品端改用既有的 `storage.atomic_files.replace_atomic`，參考 [patches/04](patches/04-shared-file-writes.patch)；六個辨識工作程序在另一個環境，各自的 `_atomic_write` 要加上同樣的等待 | `case_shared_file_writes.py`；Windows 用 `windows/share_lock.py` |
| **R3** | 從現行原始碼建不出可用的 Linux 容器，也存不了 API 金鑰 | 啟動與金鑰見 [patches/05](patches/05-linux-container.patch)。`quick_setup`、`model_workshop`、`platform_mpv` 的容器分支也在 0.8.2 消失，要對照 `d892ffe8` 補回，補丁沒有包含 | `case_container.py`，加 `--no-compat` |
| **R12** | 物件遮罩追蹤完成後，寫著用時與範圍的結果卡片和「再追一次」等按鈕一閃就沒 | 遮罩面板記住自己最後寫入的歷史位置，不要只看「正在寫入」旗標。參考 [patches/06](patches/06-mask-tracking-result.patch)。套用後，專案裡三個沒改過、目前失敗的遮罩測試也會通過 | `case_mask_tracking.py` |
| **R13** | 連續兩次當掉後選「不保存」，下次開啟又自動帶回更早那次的內容 | 規則已決定，見下面「產品已決定的規則」 | `case_discarded_recovery.py` |
| **R8**、**D10** | 更換來源檔、拆出聲音會改動已鎖定的軌 | 時間軸補丁 07、06 | `-k replacing_a_file_leaves`、`-k detaching_sound_leaves` |
| **R9** | 沒有聲音的軌，最後一段畫面消失時音量關鍵幀一起不見 | 時間軸補丁 14 | `-k volume_key` |
| **R10** | 64 句以上的工程拆分有譯文的字幕後，歷史不能再往回走 | 時間軸補丁 17 | `-k divided_translated_caption_in_a_longer` |
| **D6** | 非 1 倍速片段每拉一次邊緣就偏一點 | 時間軸補丁 20，在新 main 上要重做 | `-k "another_speed or fast_clip or forty_times or both_edges"` |
| **D7**（已修好） | 存檔把主影片長度拉長到時間軸結尾 | [NOTBAD314/2ByteASR#68](https://github.com/NOTBAD314/2ByteASR/pull/68) 已合併 | `-k does_not_stretch` |
| **D8** | 清空的譯文拆分後又被填回；合併拆過的片段會重複譯文 | 時間軸補丁 19、16 | `-k "took_away or repeats_no or leaves_out"` |
| **D9** | 合併交換過先後的字幕後，逐字時間遺失；相鄰兩字先後改過也會 | 時間軸補丁 08 只修前一種；後一種還沒有補丁 | `-k "word_times or neighbouring"` |
| **D11** | 貼上、換軌與空軌的四種邊界 | 時間軸補丁 05、13、15、18 | `-k "paste or copying_beside or unlocking or middle_lane"` |

表中只寫 `-k` 的，都是 `case_editing_core.py`。

## 產品已決定的規則

使用者在 2026-12-27 決定了下面五項，修復 PR 見上表。

- **D4：鎖定的字幕不能被晚到的結果改動。** 字幕鎖定後才回來的背景翻譯或聽校，一律不寫入。修法：時間軸補丁 10。重現：`case_editing_core.py -k locked_captions_alone`。
- **D5：保留「手動文字」保護。** 手動改過的字幕拆分、合併、複製或被波紋切斷後，新字幕都要繼承保護；一句手動、一句自動的合併後也算手動。目前沒有補丁：保護記在舊字幕編號上（`studio_commands.py` 寫入 `manual_caption_text`，`studio_reasr.py::protected_reasr_ids` 讀取），要讓新編號繼承。重現：`case_editing_core.py -k "stay_protected or stays_protected"`。
- **R14：兩種譯名都沒用到就要提醒。** 同一個詞登記了兩種譯名、用備註區分時，譯文兩種都沒出現就列入待確認；用了其中任何一種就通過。這是 1.0.1 以前的行為，1.0.2 起 `validation_issues` 開頭略過了所有標成 `conflict` 的詞。例子：Apple 登記成「苹果公司（仅公司名称）」與「苹果（仅水果）」，譯成「我吃了一个水果」要提醒。
  - 修法：每一筆都有備註、而且備註互不相同時，不要略過。在 `d0267256` 上試過，`test_translation_name_contract.py` 原本失敗的 `test_context_notes_cannot_silently_waive_name_validation` 轉為通過，`test_term_window.py` 與 `test_multilingual_terms.py` 的衝突測試也都照樣通過。
  - 範圍：兩個詞庫互相衝突又**沒有備註**時維持不提醒，`test_multilingual_terms.py::test_multi_library_conflict_and_visible_priority` 明確要求這樣，不要改那個測試。
  - 重現：`case_same_name_terms.py`。
- **R13：選「不保存」後，不能再帶回更早那份。** 可以刪復原檔，但只刪使用者剛拒絕的那一份，而且要先確認內容沒變；別的視窗的復原檔不動。`test_candy_prompts.py::test_dont_save_takes_the_recovery_point_with_it` 要求連別的檔案一起清掉，和這個決定不同，所以仍會失敗；不要為了讓它通過而多刪檔案，也不要改那個測試。
- **R5：真的用了英文字型的工程，1.3.1 以前打不開是可以接受的。** 讓舊版打開再存檔會默默丟掉英文字型。沒有用到的工程必須能打開。

## 第三優先：小問題

| 項目 | 修法 |
|---|---|
| **R11** 兔白在對話裡按完一直推 | `design/bunny_moves.py` 的 `MOVES` 有兩個 `'push'`，`_push` 也定義兩次。第二組改名，跑腿的畫面改用新名 |
| **S1** 模型卡第一次顯示沒有重算欄寬 | `ModelCard.showEvent` 定義兩次，合併成一個，兩邊的工作都要做 |
| **S2** `translation_revisions`、`mark_manual_intent` 各有兩份 | 刪掉 `subtitle_translation.py` 裡較前面的兩個，目前生效的是後面的 |
| **P2** 字幕交界處留下空白 | `restore_source_text` 的提早回傳移到去空白之後；`test_whitespace_recognition.py` 目前失敗，修好會通過 |

## 比修 bug 更省事的三個防護

這三項做完，本次找到的 14 個歷史回歸裡至少 8 個會在發行前被擋下：R1～R4、R11 靠第 1 項，R12～R14 早就有失敗的測試，只是沒有人看到。

1. **發行快照前比對公開 main。** 對上一個公開提交執行一次，看「函式退回舊版寫法」「匯入已經搬走的模組」「重複定義」三段：

```bash
python research/historical_regression/impact/impact.py --base origin/main --fail-on-risk
```

2. **讓 CI 真的執行測試，發行提交不要標 `[skip ci]`。** 套件已由 [NOTBAD314/2ByteASR#30](https://github.com/NOTBAD314/2ByteASR/pull/30) 補齊，完整測試也因為 [NOTBAD314/2ByteASR#38](https://github.com/NOTBAD314/2ByteASR/pull/38) 在 2026-12-27 合併而開始執行：分成十份，一個檔案出錯不再擋住其他檔案。下列 13 個檔案仍然無法匯入，要逐一處理：

| 原因 | 測試檔（省略 `test_`） | 處理 |
|---|---|---|
| 素材從未公開 | `grouping_decision_chain`、`grouping_offset_snap`、`luoke_grouping_regressions`、`home_colours`、`recording_23121424_review`、`studio_design_json_failure` | 公開去識別後的素材，或在素材不存在時明確略過並寫出原因 |
| 測試對象從未公開 | `optional_bootstrap_managed_contract`、`optional_model_details` | 從 0.6.5 加入時就無法執行，請決定公開對應的檔案或移除測試 |
| 模組在 1.1.0 移除 | `ctc_alignment`、`ctc_workshop_entry`、`open_followup_timing`、`refinement_acoustic_edges` | 確認功能是刻意移除後，由你決定是否退役；不要為了變綠直接刪 |
| 函式在 1.2.0 移除 | `translation_request_diagnostics` | 改測取代它的行為 |

3. **把「新欄位只在用到時才寫入」變成測試。** `case_older_program_opens.py` 可以直接搬進 `tests/`：每次加欄位都會檢查上一版還讀不讀得到。
