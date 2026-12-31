"""Offline, dependency-free report. Read only the local evidence directory."""
import argparse
import collections
import csv
import html
import json
import math
from pathlib import Path
from statistics import median

LABELS = {'q':'Q 前切','w':'W 後切','delete':'普通刪除','batch_delete':'批次刪除','ripple':'波紋刪除',
          'undo':'復原','redo':'重做','text':'改字','play':'播放','pause':'暫停','split':'切割',
          'seek':'跳轉','zoom':'縮放','scroll':'捲動','select':'影片選取','marquee':'框選',
          'save':'手動儲存','autosave':'自動儲存','style_commit':'樣式','cue_select':'字幕選取',
          'subtitle_select':'字幕選取','open':'開啟','reload':'重開'}
def label(k):
    return LABELS.get(k,k)


def quant(values, q=.95, minimum=1):
    a = sorted(v for v in values if isinstance(v,(float,int)))
    return a[math.ceil(q*len(a))-1] if len(a)>=minimum else None


def fmt(x):
    return '—' if x is None else f'{x:,.3f}' if isinstance(x,float) else str(x)


def stats(values):
    return [len(values),median(values) if values else None,quant(values,.95,20),quant(values,.99,20),max(values,default=None)]


def table(headers,rows):
    return ('<div class="table"><table><thead><tr>'+''.join('<th>'+html.escape(s)+'</th>' for s in headers)
            +'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+html.escape(fmt(x))+'</td>' for x in row)+'</tr>' for row in rows)
            +'</tbody></table></div>')


def chart(title, points, unit='', color='#087868'):
    data = [(x,y) for x,y in points if y is not None]
    if not data:return ''
    low=min(y for _,y in data)
    high=max(y for _,y in data)
    floor=max(0,low-.15*(high-low)) if low!=high else 0
    top=high+.08*(high-floor) or 1
    x0,x1=data[0][0],data[-1][0]
    cells=['<section><h3>'+title+'</h3><svg viewBox="0 0 520 196" role="img" aria-label="'+title+'">']
    for i in range(4):
        value=floor+i*(top-floor)/3
        cells.append(f'<path d="M68 {162-i*46} H503" stroke="#d8e5e7"/><text x="63" y="{166-i*46}" text-anchor="end">{value:,.2f}</text>')
    xy=[(68+(x-x0)*435/max(x1-x0,1),162-(y-floor)*138/(top-floor)) for x,y in data]
    cells.append('<polyline stroke="'+color+'" stroke-width="2.3" fill="none" points="'+' '.join(f'{x:.2f},{y:.2f}' for x,y in xy)+'"/>')
    for i,(x,y) in enumerate(xy):
        a,b=data[i]
        cells.append(f'<circle cx="{x}" cy="{y}" r="3.3" fill="{color}"><title>{a} · {b:,.4f} {unit}</title></circle>')
        if i in (0,len(xy)-1) or (len(data)>=20 and i%5==4 and i<len(data)-3):
            cells.append(f'<text x="{x}" y="185" text-anchor="middle">{a}</text>')
    cells.append('</svg></section>')
    return ''.join(cells)


def export_csv(path, data):
    if not data:return
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in data for k in r)))
        writer.writeheader()
        for r in data:
            writer.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in r.items()})


def main(root):
    evidence=root/'evidence'
    def read(path):
        return json.loads((evidence/path).read_bytes())
    events=[json.loads(s) for s in (evidence/'soak/events.jsonl').read_text(encoding='utf8').splitlines()]
    def take(k):return [e for e in events if e['event']==k]
    ops=take('operation')
    records=take('resources')
    gaps=take('gap')
    saves=take('saved')
    gc=take('gc')
    gpu=lambda r: r['gpu_device_util_decoder_pct_used_mib']
    completed=take('completed')
    frames=take('mpv_frame')
    grouped=collections.defaultdict(list)
    for r in ops: grouped[r['name']].append(r)
    timings=read('growth.json')
    runs=timings['samples']
    stages=read('lifecycle/timing.json')
    sizes=read('storage/prototype.json')
    baseline=sizes['source_size']
    migrated=next(row['bytes'] for row in stages if row['op']=='migration-save')
    samples=[]
    for r in records:
        procs=r['processes']
        resources=dict(minute=r['minute'],sample_time=r['sample_start_s'],end_time=r['at_s'],
            rss_mib=sum(p['rss'] for p in procs)/2**20,handles=sum(p['handles'] for p in procs),
            processes=len(procs),mpv=r['player_count'],rust_live_mib=r['rust']['live_bytes']/2**20,
            objects=r['python_objects'],cache_mib=r['cache_bytes']/2**20,project_bytes=r['project_bytes'],
            gpu=gpu(r),saving=r['saving'],qt_tasks=r['qt_tasks'],threads=r['python_threads'],
            files=sum(p['open_files'] for p in procs if isinstance(p.get('open_files'),int)),
            pid_cpu_seconds={str(p['pid']):p['cpu_s'] for p in procs})
        sample=[s['elapsed_ms'] for s in ops if s['minute']==r['minute']]
        resources.update(dict(n=len(sample),p50=quant(sample,.5),p95=quant(sample),p99=quant(sample,.99),
                              max_ms=max(sample,default=0)))
        samples.append(resources)
    export_csv(root/'minutes.csv',samples)
    export_csv(root/'operations.csv',ops)
    export_csv(root/'gaps.csv',gaps)
    export_csv(root/'saves.csv',saves)
    export_csv(root/'gc.csv',gc)
    export_csv(root/'history.csv',runs)
    s=['''<!DOCTYPE html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>兔白字幕 · 夜間工程驗收</title><style>
*{box-sizing:border-box}body{font:16px/1.7 "Microsoft JhengHei",sans-serif;background:#f3f6f6;color:#172e3c;margin:0}
main{max-width:1160px;margin:auto;padding:3.5vw 3vw 7vh}h1{font-size:clamp(27px,4vw,47px);line-height:1.23;margin:8px 0 20px}
h2{font-size:24px;margin:38px 0 10px}h3{font-size:16px;margin:6px 12px}p{max-width:90ch}
small{color:#435862}a{color:#087565}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(410px,100%),1fr));gap:14px;margin:18px 0}
section,.table,details{background:white;border:1px solid #dce6e8;border-radius:10px;padding:10px;overflow:auto}
.table{padding:0}table{width:100%;border-collapse:collapse;font-size:14px;white-space:nowrap;font-variant-numeric:tabular-nums}
td,th{padding:8px 12px;text-align:right;border-bottom:1px solid #edf1f2}th{background:#1b3a4a;color:white;position:sticky;top:0}
td:first-child,th:first-child{text-align:left}tr:hover{background:#eff9f7}text{font-size:11px;fill:#456170}
svg{width:100%}.tag{color:#087868;font-weight:bold;letter-spacing:2px}details{margin:12px 0;padding:12px}summary{cursor:pointer;font-weight:bold}strong{color:#00695d}.note{padding:14px 22px;background:#fff7e4;border-left:4px solid #c98426} @media print{section,table{break-inside:avoid}}
</style><main><div class="tag">2BYTEASR　/　2026.12.24</div><h1>Rust 文件核心與 Studio 夜間驗收</h1>''']
    add=s.append
    add(f'<p>隔離測試，{len(records)} 個分鐘樣本，{len(ops):,} 次視窗操作。S6 原始工程 {baseline/1e6:.2f} MB，攜帶辨識附件的單檔 {migrated/1e6:.2f} MB，縮小 <strong>{100*(1-migrated/baseline):.2f}%</strong>。</p>')
    add('<p class="note">虛擬化文件視窗只涵蓋素材預覽、字幕與部分剪輯。日常完整工作台的特效、混音及所有面板並未在此視窗同時運行。兩輪 Qt 事件不等於螢幕呈現或所有背景工作完成。少於 20 筆的 P95／P99 留白。</p>')
    add('<p><a href="operations.csv">逐操作 CSV</a>　<a href="minutes.csv">資源</a>　<a href="gc.csv">GC</a>　<a href="saves.csv">儲存</a>　<a href="gaps.csv">事件間隔</a>　<a href="evidence/soak/events.jsonl">原始紀錄</a></p>')
    add('<h2>一、實窗持續操作</h2>')
    add(f'<p>實測長度 {completed[-1]["wall_s"]/60:.2f} 分鐘。使用 2,500 條字幕、1,000 段影片與實際 mpv。每 10 分鐘關閉並重開。解碼幀碼吻合 {sum(x["actual"]==x["expected"] for x in frames)}/{len(frames)}，可核對的桌面幀碼吻合 {sum(x["desktop"]==x["expected"] for x in frames)}/{len(frames)}。</p>' if completed else '<p>未完成，以下只有已記錄樣本。</p>')
    add('<div class="grid">')
    for field,title,unit in [('p95','每分鐘操作 P95 · ms','ms'),('rss_mib','程序樹 RSS 加總 · MiB','MiB'),('objects','Python 受追蹤物件 · 個',''),('rust_live_mib','Rust 配置器存活量 · MiB','MiB'),('project_bytes','單檔大小 · bytes','bytes'),('handles','程序控制代碼 · 個','')]:
        add(chart(title,[(r['minute'],r[field]) for r in samples],unit))
    add('</div><small>曲線以分鐘為橫軸，懸停可看數值。程序與 GPU 在每分鐘前段取樣，Rust 配置與 Python 物件在分鐘末記錄。GPU 為整卡值。RSS 可能重複計算共享記憶體。</small>')
    heads=['項目','筆數','P50','P95','P99','最大']
    add(table(heads+['超過 50','超過 100','超過 500','超過 1000'],[[f'第 {b*10-9}–{b*10} 分鐘',*stats(vals),*(sum(v>z for v in vals) for z in (50,100,500,1000))] for b in (1,2,3) if (vals:=[r['elapsed_ms'] for r in ops if r['block']==b])]))
    add('<h3>各操作分布 · ms</h3>')
    add(table(heads,[[label(k), *stats([r['elapsed_ms'] for r in v])] for k,v in sorted(grouped.items())]))
    add('<h2>二、GC、儲存與視窗釋放</h2>')
    add(table(heads,[[f'GC {i} 代',*stats([r['pause_ms'] for r in gc if r['generation']==i])] for i in range(3)]+
              [[f'儲存 · {k}',*stats([r['duration_ms'] for r in saves if r['kind']==k])] for k in ('manual','auto','save_as')]+
              [['Qt 計時器間隔 > 50 ms',*stats([r['gap_ms'] for r in gaps])]]))
    add('<div class="grid">')
    add(chart('每分鐘最長 GC · ms',[(i,max([v['pause_ms'] for v in gc if v['minute']==i] or [0])) for i in range(1,len(records)+1)],'ms','#b55f1d'))
    add(chart('自動及手動存檔耗時 · ms',[(i+1,v['duration_ms']) for i,v in enumerate(saves) if v['kind']!='save_as'],'ms'))
    add('</div>')
    add(table(['關窗秒數','完成耗時 ms','GUI RSS MiB','物件數','視窗／播放器／客戶端殘留','殘留子程序'],[[r['at_s'],r['elapsed_ms'],r['rss']/2**20,r['objects'],r['retained'],r['remaining']] for r in take('close')]))
    add('<p>存檔為發起至確認持久化，包含回執輪詢。計時器每 10 ms 喚醒，超過 50 ms 才記錄。回調時的操作可能晚於阻塞來源，不能把間隔直接算給該按鍵。</p>')
    add('<h2>三、最慢 20 筆操作</h2>')
    worst=[]
    for r in sorted(ops,key=lambda x:-x['elapsed_ms'])[:20]:
        rpc=r.get('rpc_ms',{})
        hot=max(rpc,key=rpc.get) if rpc else '—'
        dominant='Qt 事件／繪製' if r['qt_ms']>=r['dispatch_ms'] else '文件往返' if sum(rpc.values())>=r['dispatch_ms']/2 else '前台分派'
        worst.append([r['at_s'],label(r['name']),r['elapsed_ms'],r['dispatch_ms'],r['qt_ms'],hot,rpc.get(hot),dominant])
    add(table(['秒','操作','全程','分派','Qt 事件','最長請求','請求 ms','主要觀測區段'],worst))
    add('<small>請求包含在分派或 Qt 事件內，不能重複加總。「主要觀測區段」僅是分段定位，沒有逐筆函式剖析時無法確定完整因果。</small>')
    add('<h2>四、連續 1,000 次 Q 與完整復原</h2><p>以下為 Rust 程序加 IPC 的提交測量，與實窗呈現分列。每點對應一次歷史深度檢查。</p><div class="grid">')
    add(chart('每段 Q 的 P95 · ms',[(r['depth'],(r['interval_ms'] or {}).get('p95')) for r in runs],'ms'))
    add(chart('歷史物件估算 · KiB',[(r['depth'],r['history']['history_estimate_bytes']/1024) for r in runs],'KiB'))
    add(chart('Rust 配置量 · KiB',[(r['depth'],r['history']['live_bytes']/1024) for r in runs],'KiB'))
    add(chart('Python list 數量',[(r['depth'],r['lists']) for r in runs]))
    add('</div>')
    add(table(['深度','Python 物件','list','程序合計 MiB','Rust 配置 KiB','歷史估算 KiB','最大 GC ms'],[[r['depth'],r['tracked'],r['lists'],r['rss_sum']/2**20,r['history']['live_bytes']/1024,r['history']['history_estimate_bytes']/1024,r['gc_max_ms']] for r in runs]))
    add('<h2>五、S6 實際遷移及交易</h2>')
    add(table(['操作','耗時 ms','檔案 bytes','新增 bytes','交易數'],[[r['op'],r['ms'],r.get('bytes'),r.get('growth'),r.get('records')] for r in stages]))
    add('<p>舊歷史保留於壓縮基底，新增交易保存差異及分支。素材檔依原路徑引用，並未把原始影片打包進單檔。冷啟動沒有清空作業系統快取。</p>')
    add('<h2>六、各版視窗對比</h2>')
    add('<p>每版 1440 × 925，125% 縮放，兩輪相同操作。Claude 與第三階段啟動各有一次播放器未就緒警告，待確認 mpv 可用才計時。第四、五階段使用功能較少的獨立視窗。A、D 的 20 輪資料採用最佳化前版本，E 採用最佳化後版本。</p>')
    wide=[]
    for name in ['A','D','E']:
        matrix={}
        for f in sorted((evidence/'matched').glob('*/'+name+'/metrics.json')):
            d=json.loads(f.read_bytes())
            if not d.get('completed') or d.get('exception') or d.get('errors'):continue
            rows=d.get('rows',[])
            for op in sorted({r['name'] for r in rows if 'name' in r}):
                times=[r['elapsed'] for r in rows if r.get('name')==op and 'elapsed' in r]
                if times:wide.append([name,f.parents[1].name,label(op),*stats(times)])
    if wide:
        labels=['規模','來源',*heads]
        export_csv(root/'versions.csv',[dict(zip(labels,row)) for row in wide])
        add(table(labels,wide))
    add('<h3>萬條字幕調整前後 · P95 毫秒</h3>')
    old=read('baselines/gui-E.json')['summary']
    new=read('gui/E/metrics.json')['summary']
    add(table(['操作','調整前','調整後'],[[label(k),old[k]['elapsed']['p95'],new[k]['elapsed']['p95']] for k in sorted(new) if 'p95' in new[k].get('elapsed',{})]))
    for path in sorted((evidence/'gui').glob('*/metrics.json')):
        data=json.loads(path.read_bytes())
        add('<details open><summary>'+html.escape(path.parent.name)+' · '+str(data['cues'])+' 條字幕，'+str(data['clips'])+' 片段</summary>')
        lines=[]
        for k in sorted(data['summary']):
            vals=[r for r in data['rows'] if r['name']==k and 'elapsed' in r]
            if vals:lines.append([label(k),*stats([x['elapsed'] for x in vals]),*[quant([x.get(metric) for x in vals],.95,20) for metric in ('commit_ms','timeline_ms','list_ms','ready_ms')]])
        add(table(heads+['提交 P95','時間軸 P95','列表 P95','可接收事件 P95'],lines))
        add('</details>')
    add('<h2>七、風險與驗收範圍</h2><p>Python 保留 PySide6、AI、媒體引擎調度與原版工程模式。Rust 文件程序管理已遷移資料、分支、查詢、位移、儲存及來源時鐘。未支援的進階效果和字級關聯應拒絕修改。字幕文字與素材預覽不等於最終合成畫面。無實體斷電、外接硬碟或網路儲存保證。詳見 <a href="README.md">交付說明</a>。</p></main></html>')
    (root/'Night.html').write_text(''.join(s),encoding='utf8')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    main(p.parse_args().root)
