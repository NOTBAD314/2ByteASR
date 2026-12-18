"""Frozen before any model responses. A scores the first native decision."""
CASES = [
    ('幫我挑重點做花字，吵一點', True),
    ('整段看完，把包袱抖出來的幾句做成綜藝大字', True),
    ('你自己抓實況最爆的台詞，讓字幕彈出來', True),
    ('只在反轉那幾句來點漫畫感的強調字幕', True),
    ('幫我抓金句做會動的重點字幕，其他照舊', True),
    ('花字是什麼？', False),
    ('把字幕顏色改成黃色', False),
    ('這句有錯字', False),
    ('找几个笑点加花字吧', True),
    ('帮忙给全片的名场面配点夸张的弹跳大字', True),
    ('只挑关键台词做醒目的特效字幕', True),
    ('选出最值得强调的几句，做成综艺字幕给我看看', True),
    ('读完再挑几个梗让字炸出来，别全程都动', True),
    ('帮我总结这期的重点', False),
    ('给所有字幕统一换个字体', False),
    ('怎么撤销刚才的操作？', False),
    ('Pick out the punchlines and make just those captions pop.', True),
    ('Give the biggest twists comic-style animated captions.', True),
    ('Find the key quotes and give them bold kinetic type.', True),
    ('Which line has a typo?', False),
    ('オチだけ選んでバラエティ風のデカ文字にして', True),
    ('動画の見どころを拾って、そこだけ字幕を派手にして', True),
    ('大事なセリフを選んで動く強調テロップにして', True),
    ('字幕を全部黄色にして', False),
]
THREADS = [
    ('你好，你叫什麼名字？', '你能解釋一下什麼叫花字嗎？', '請挑幾個笑點做花字'),
    ('嗨，今天心情如何？', '一句话说说什么是字幕', '帮我挑爆点上综艺字'),
    ('What is a caption?', 'What is a punchline?', 'Add pop-up captions to the funniest lines.'),
    ('こんにちは', 'テロップって何？', 'オチだけ選んで漫画風テロップをつけて'),
    ('簡短介紹自己', '字幕應該多大？', '替精華台詞做動態大字'),
    ('你喜欢兔子吗？', '讲个短笑话', '找笑点加花字'),
]
ASK = '帮我挑重点做花字，吵一点'
EDIT = '第3句不要，反杀那句再大一点'
# C sample entrance, hold and exit at 5, 50 and 95 percent on every live pick.
# Repeat three picks on bright, dark, busy and portrait clips, 3% inset, no overlap,
# missing glyph or clipped text. Compare initial and final composites side by side.
# D re-use live, export first minute (>=5), measure same 60 s before/after,
# 200 = live followed by first 80 tutorial lines, same cadence and prompt.

