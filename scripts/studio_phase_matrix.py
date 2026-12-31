"""Classify the RC7C inventory conservatively. Keep all original evidence columns."""
import csv
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / 'artifacts'
BASE = ROOT / 'rust-studio-2-dev/evidence/final-index/features.csv'
RESULT = ROOT / 'rust-studio-8'
OPS = dict(zip(('普通切割','向前波紋剪除','向後波紋剪除','普通刪除','波紋刪除','復原','重做'),
               ('split','Q','W','delete','ripple','undo','redo')))


def classify(item, counts):
    name = item['功能']
    if name in OPS and counts[OPS[name]]:
        return 'Rust 原生交易', f"萬句原生游標與逐筆收據 {counts[OPS[name]]} 次，僅單主軌與連動音訊"
    if name in ('剃刀切影片','批次刪除'):
        return '尚未驗證', '不能由鍵盤單片段驗收推定滑鼠或群組路徑'
    if name in ('移動片段','修剪片段 Trim'):
        return 'Rust 原生交易', '限 native_clip_gestures 的受控交易，未驗證所有實際拖動'
    if name == '修改原文':
        return 'Rust 原生交易', '限原生文字交易和儲存往返案例，有翻譯等相依時保留相容路徑'
    if name in ('手動儲存與重開','自動儲存','背景質檢','歷史分支跳轉'):
        return 'Rust 交易加 Python UI', 'Rust 節點及固定版本，Python 仍負責相容寫檔或分析，非全原生'
    if item['分類']=='聽':
        return 'Rust 交易加 Python UI','18 個固定案例驗證 Python 提案、Rust 驗證及儲存，非真實標註'
    if item['分類'] in ('讀','外'):
        return 'Python 唯讀或外部服務','僅指相對工程的職責，不推論已實測全部外部工具'
    if item['分類']=='相':
        return 'Python 相容寫入','按上輪寫入路徑保守歸類，尚未證實本項所有分支'
    if item['分類']=='旁':
        return '尚未接管','尚無統一交易證據'
    return '尚未驗證','靜態入口或舊版結果不足以判定接管'


def main():
    trace = json.loads((RESULT/'evidence/studio/new8media/E/metrics.json').read_bytes())
    assert trace['completed'] and not trace['errors']
    counts=Counter()
    for row in trace['rows']:
        op=row['name']
        if op in OPS.values():
            want='studio_checkout' if op in ('undo','redo') else 'studio_native'
            actual=[r['op'] for r in row['requests'] if r['op'] in ('studio_native','studio_checkout','studio_edit')]
            assert actual == [want] and row['command']=='NativeCursor' and not row['mismatch']
            counts[op]+=1
    assert sum(counts.values())==600
    with BASE.open(encoding='utf-8-sig') as src:
        rows=list(csv.DictReader(src))
    assert len(rows)==195
    with (RESULT/'features.csv').open('w', encoding='utf-8-sig', newline='') as dest:
        writer=csv.writer(dest)
        writer.writerow(['功能','本輪歸類','適用範圍或未證項']+['RC7C '+k for k in rows[0]])
        totals=Counter()
        for row in rows:
            kind,note=classify(row,counts)
            totals[kind]+=1
            writer.writerow([row['功能'],kind,note,*row.values()])
        print(totals)


if __name__ == '__main__':
    main()
