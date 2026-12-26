"""Extract the bug-fix entries of every release note (Chinese part) and tag them with the 15 modules."""
import json, re, subprocess, sys
from pathlib import Path
ROOT = Path(sys.argv[1]); OUT = Path(sys.argv[2])
MODULES = [
 ('時間軸', r'时间轴|時間軸|剪点|切割|分割|轨道|字幕轨|嵌套|波纹|播放头|剃刀|片段|剪辑'),
 ('字幕讀寫', r'SRT|ASS|TXT|导出字幕|分轨导入|字幕文件'),
 ('播放器', r'播放|预览|暂停|画面|黑屏|灰屏|seek|跳转|倍速'),
 ('AI校對', r'校对|審核|审核|建议|AI 清理|批量替换|标点|采纳|改字'),
 ('斷句', r'断句|切分|保真|重建|语气词|拆|一条|换行'),
 ('翻譯', r'译文|翻译|双语|语言'),
 ('工程格式', r'工程文件|旧工程|工程打不开|另存|存档|保存|写回|工程库'),
 ('歷史', r'撤销|重做|历史|恢复版本|自动恢复'),
 ('快取', r'缓存|cache|索引|指纹'),
 ('匯出', r'压制|导出|成片|编码|MKV|FFmpeg|渲染'),
 ('說話人', r'说话人|声纹|双人|人物'),
 ('音訊', r'音频|声音|波形|音量|混音|人声|录音|听'),
 ('背景任務', r'任务|后台|取消|续传|下载|重试|超时|识别|云端|队列|模型'),
 ('UI事件', r'窗口|对话框|按钮|按键|快捷键|下拉|点击|点开|弹窗|滚轮|按 |界面|列表|主题|菜单'),
 ('封裝', r'安装|更新|升级|DMG|Mac|macOS|Windows|运行环境|CUDA|签名|缩放'),
]
def chinese_part(text):
    m = re.search(r'\n(#+ English|<summary><b>English)', text)
    return text[:m.start()] if m and m.start() > 400 else text
rows = []
def add(version, title, where, line):
    clean = re.sub(r'<[^>]+>', '', line).strip().lstrip('-').strip()
    clean = re.sub(r'\*\*|`', '', clean)
    if len(clean) < 9: return
    rows.append(dict(id=f'{version}#{sum(r["version"] == version for r in rows) + 1}', version=version, text=clean[:600], source=where,
                     modules=[n for n, p in MODULES if re.search(p, clean)]))
for path in sorted((ROOT / 'docs/releases').glob('*.md'), key=lambda p: [int(x) if x.isdigit() else x for x in re.split(r'[.\-]', p.stem)][:3]):
    if 'known' in path.name or 'gitcode' in path.name: continue
    version = path.stem; keep = False
    for number, line in enumerate(chinese_part(path.read_text('utf-8-sig')).splitlines(), 1):
        if re.match(r'^#+ ', line) or '<summary>' in line:
            head = re.sub(r'<[^>]+>', '', line)
            if re.match(r'^#+ ', line) or re.search('另外|点开', head):
                keep = bool(re.search(r'修正|修复|修好|问题|修了什么|另外 \d+ 个', head)) and not re.search('已知|限制|怎么', head)
            continue
        if keep and version == '1.3.0' and '已知问题' in line: break
        if keep and re.match(r'^\s*- ', line): add(version, '', f'{path.relative_to(ROOT)}:{number}', line)
        elif keep and line.startswith('最常碰到的'):
            for part in re.split('；', line.split('：', 1)[1]): add(version, '', f'{path.relative_to(ROOT)}:{number}', part)
OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1), 'utf8')
from collections import Counter
print(len(rows)); print(Counter(r['version'] for r in rows)); print(Counter(m for r in rows for m in r['modules']).most_common())
print([r for r in rows if not r['modules']][:20])
