# 給 Codex：先修什麼

目前版本 1.3.3。每一組都有失敗的案例，修好的標準就是案例通過，而且 guard 案例仍然通過。輸入、預期與說明在 [OPEN_DEFECTS.md](OPEN_DEFECTS.md)。

```bash
python -m issue_regression run --issue 28 -v
```

## 建議順序

| 順序 | 編號 | 做什麼 | 為什麼先做 |
|---|---|---|---|
| 1 | D1 | #28：1.3.2 修正時新增的誤擋（中譯英的 an、twice、first、half past、yuan；日文的百元店） | 1.3.1 可以用，現在不行 |
| 2 | D7 | #27：1.3.2 留下的「3，5，7」搜尋與合併後少句號 | 其中兩個是 1.3.2 才壞的，改動小 |
| 3 | D2、D3 | #28：時間的「半」、24 小時制、`1万2000`、韓文 만／억 | 正常影片常出現，重試也不會成功 |
| 4 | D6 | #27：在工作台打開「添加標點」時也要判斷未完句 | 回報者很可能就是這樣操作 |
| 5 | D9 | #26：「重翻此句」的失敗說明與定位 | 同一個問題的另一個入口 |
| 6 | D8、D4 | 更多未完句型；半、折扣、分數 | 需要先決定做法，見下方 |
| 7 | D5、D10、D11 | 慣用語、其他標點、其他靜默標記 | 少見 |

## 需要維護者決定

1. **數字檢查擋下後怎麼辦（D4、D5）。** 現在是直接算失敗，使用者沒有辦法接受譯文。這個檢查從 0.9.0 起每次都只補看得到的寫法，下一種寫法又會再被回報。建議：重試後模型仍給同樣譯文時，保留譯文並標示「請檢查數字」。真的錯數仍會被看到，但不會讓使用者卡住。
   若採用，檢查本身仍要回報不符，`translation.validate` 的 guard 都不用改。只有 `28-run-really-wrong` 的意思會變：它現在要求一直錯數就算失敗。請由維護者決定後再改它的 `expect`，並在 `why` 寫明原因。
2. **主語和謂語被切開（D8）。** 詞表猜不出「我觉得这个游戏｜真的很好玩」。斷句階段知道兩條來自同一句，把這個資訊帶到標點階段比較可靠。

## 每一組的重點

- **#28** 在 `twobyteasr/subtitle_rules/translation_fidelity.py` 的 `_tokens`。Hy-MT 走另一種問答格式，收不到修正提示，所以 `28-run-hymt-*` 要一起看。翻譯視窗的 `failure_reason` 沒有 `number_mismatch` 的說明，只顯示「没有通过检查」，使用者看不出是數字的問題。
- **#27 標點**有三個入口：辨識前的設定、寫出的檔案、工作台開關。1.3.2 只處理前兩個。工作台的入口是 `studio_punctuation.py` 的 `SetPunctuationStyleCommand`；判斷函式 `recognition_continuation_rows` 已經有了。
- **#27 搜尋**在 `studio_text_tools.py:133` 附近。`1，000` 的保護要保留。
- **#26** 在 `translation_actions.py`。翻譯視窗那條路徑已修好（1.3.1），儲存再打開也正常。

## 已過期的既有測試

這幾個測試在 1.3.3 失敗，但對應的功能是正常的。我沒有修改它們，請維護者決定怎麼更新。

| 測試 | 原因 |
|---|---|
| `test_editor_review_interaction.py::test_review_split_recomputes_the_terminology_suggestion_for_its_own_part` | 1.2.3 起標記改成背景計算，測試讀得太早 |
| `test_editor_review_interaction.py::test_review_real_red_click_keeps_widgets_offsets_and_empty_exit`、`::test_same_red_pixel_twice_does_not_confirm_caption` | 測試裡的假函式少了 `readings` 參數 |
| `test_feedback_settings_lifecycle.py::test_invalid_numeric_preference_does_not_prevent_settings_open`、`::test_repair_save_backs_up_original_and_preserves_unknown_fields` | 預期自動儲存 60 秒，現在預設 30 秒 |
| `test_feedback_settings_lifecycle.py::test_settings_report_accepts_input_without_dismissing_settings` | 1.3.2 起匯出延後開始，測試沒有等待 |
| `test_recognition_progress_and_recovery.py::test_live_job_routes_keep_progress_and_cancel_the_same_worker[success]` | 結束狀態改成稍後才更新，測試只等 6 秒 |

#22 和 #24 沒有復發，由新的 `tests/test_issue_regression_screens.py` 確認；它會等到畫面完成才檢查。

同一個檔案的 `test_owned_api_cancel_terminates_requests_and_process_tree` 在這個 Linux 容器也失敗，原因沒有查。它和 #24 的「取消」有關，建議在 Windows 上確認一次。

## 合併時注意

- 沒有修改任何既有檔案，只新增 `issue_regression/` 與三個 `tests/test_issue_regression_*.py`。
- 公開發行的腳本會依私有來源重建 `tests/`。**請把這些檔案也合併到私有來源**，否則下次發行會被移除。`issue_regression/` 不在公開發行的清單（`SCOPED_PREFIXES`）裡，要公開的話需要加上。
- 不要為了讓測試通過而改 `expect`、放寬 guard，或把案例搬進 `open_defects.json`。規則見 [README.md](README.md#不能怎麼做)。
