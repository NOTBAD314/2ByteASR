"""Create the human-readable evaluation receipts from two complete, ordered runs."""
import json
import csv
from statistics import median
from hands_meter import OUT, database
from hands_report import load, SUITE


def deliver(a,b):
    groups=[('control',load('control')),(a,load(a)),(b,load(b))]
    titles={task.id:task for task in SUITE}
    with (OUT/'逐題結果.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['批次','題號','原始要求','狀態檢查','實際狀態或錯誤','首句秒數','總秒數','模型輪數','首輪只查',
                         '額外改動檢查','格式重問','承諾重問','步驟重問','名稱重問','成功回執重問','確認次數','實際工具'])
        for label,rows in groups:
            assert len(rows)==64
            for r in rows:
                writer.writerow([label,r['id'],r['question'],r['passed'],r['detail'],r['first'],r['elapsed'],r['rounds'],
                    r['read_first'],str(r['unexpected']),*[r['retries'].count(k) for k in ('format','promise','thin','names','claim')],
                    r['pressed'],' / '.join(', '.join(group) for group in r['calls'])])
    with database() as db:
        invoices=db.execute('SELECT id,run,task,utc,status,usd,hit,miss,tokens,tools,stream FROM costs ORDER BY id').fetchall()
    with (OUT/'請求用量.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['序號','批次','題號','UTC','HTTP','按用量計費或預留美元','命中','未命中','輸出','工具數','串流'])
        writer.writerows(invoices)
    known=sum(r[5] for r in invoices if r[8] is not None)
    holds=[r for r in invoices if r[8] is None]
    print('requests',len(invoices),'known',known,'holds',len(holds),sum(r[5] for r in holds))
    with (OUT/'20段真實對話.txt').open('w',encoding='utf8') as f:
        # Ten original tasks, five standalone and five conversational ones.
        for i,r in enumerate([*groups[-1][1][:10],*groups[-1][1][36:41],*groups[-1][1][54:59]],1):
            print(f"【{i:02d}　{r['id']}】",file=f)
            for turn in (r.get('initial'),r):
                if turn:
                    print('用戶　'+turn['question'],file=f)
                    for line in turn['said']:
                        print('兔白　'+line,file=f)
            print(file=f)


if __name__=='__main__':
    import sys
    deliver(*sys.argv[1:])

