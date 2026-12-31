"""Merge the audited 78 writes with the 57 test scopes; never infer model quality from a menu test."""
from pathlib import Path
import csv
from collections import Counter
import sys


def table(path):
    with path.open(encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def save(path,rows):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        out=csv.DictWriter(f,list(rows[0]))
        out.writeheader()
        out.writerows(rows)


def build(base,output):
    initial=table(base/'features.csv')
    index={r['功能']:r for r in table(output/'ownership.csv')}
    functional={r['功能']:r for r in table(output/'features57.csv')}
    assert len(initial)==195 and len(index)==78 and len(functional)==57
    assert set(index)=={r['功能'] for r in initial if r['本輪歸類']=='Python 相容寫入'}
    assert set(functional)=={r['功能'] for r in initial if r['本輪歸類']=='尚未驗證'}
    matrix=[]
    remaining=[]
    extra={
        1:'分箱／標籤，保留原有欄位比對',
        9:'不換源、不牽涉其他設定的軌道圖',
        17:'純原文批量替換，排除關聯詞庫、學習回調與相鄰交接',
        30:'說話人角色欄位',
        39:'沿用原有樣式定義，原位批量更新',
        40:'沿用原有樣式定義，原位批量更新',
        41:'單句現有樣式，無其他定義變更',
        42:'沿用既有樣式的參數覆寫',
        43:'沿用既有樣式的變換覆寫',
        45:'同媒體、同狀態欄位的媒體圖',
        46:'不增加新定義的效果參數',
        47:'音訊片段增益',
        55:'合法主軌選取或取消',
        56:'未鎖定的音量關鍵幀與閃避',
        65:'無自動句尾重排的標點選項',
        74:'無語音決定',
        75:'現存混語範圍決定',
        78:'有版本校驗的空來源決定',
    }
    for src in initial:
        name=src['功能']
        item=dict(功能=name,舊分類=src['本輪歸類'],提交或讀取=src['本輪歸類'],
                  入口=src['RC7C 使用入口'],本輪驗證='沿用原證據，未另作端到端驗收',
                  範圍=src['適用範圍或未證項'],收據='RC8/features.csv')
        if name in index:
            w=index[name]
            num=int(w['序'])
            direct=w['提交順序 e50ca5d50'].startswith('Rust')
            item.update(入口=w['入口'],提交或讀取='Rust 先驗主路徑' if direct else
                     ('部分 Rust 先驗' if num in extra or num in (27,29) else 'Python 暫寫提案'),
                     本輪驗證=w['核查覆蓋'],範圍=extra.get(num,w['交易限制']),收據='ownership.csv #'+str(num))
            if num in extra:
                item['本輪驗證']='有條件的共用交易程式碼；不代表每一種樣式或 UI 路徑均通過'
                if num in (1,17,30,40,41,45,47,55,56,65,74,75,78):
                    item['收據']+=' · tests/test_studio_batched_fields.py（受控交易）'
            if not direct:
                remaining.append(dict(功能=name,提交=item['提交或讀取'],範圍=item['範圍'],
                    相容分支=w['交易限制'],工廠=w['命令或工廠'],證據=item['收據']))
        if name in functional:
            w=functional[name]
            item.update(提交或讀取=w['綁定工程'],入口=w['使用入口'],本輪驗證=w['判定'],
                   範圍=w['檢查內容']+' · '+w['限制'],收據='features57.csv #'+w['序號'])
        matrix.append(item)
    assert len(remaining)==65
    save(output/'matrix195.csv',matrix)
    save(output/'compatibility.csv',remaining)
    print(len(matrix),Counter(row['提交'] for row in remaining))


if __name__=='__main__':
    build(*map(Path,sys.argv[1:]))
