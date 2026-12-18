"""Build review comparisons from the saved real frame checks."""
from io import BytesIO
from pathlib import Path
import json
import sys

from PIL import Image,ImageDraw,ImageFont
from huazi_eval import OUT
from huazi_fixtures import rows


def sheet(folder, motion=False):
    live = json.loads((folder/'live.json').read_text('utf8'))
    source = rows('live')
    items = live['plan']['items']
    width, height = 1600, 470 if motion else 550
    board = Image.new('RGB',(width,165+len(items)*height),'#10151F')
    pen = ImageDraw.Draw(board)
    def write(x,y,text,size=24,color='#EEF3F9',bold=False):
        font = ImageFont.truetype('C:/Windows/Fonts/msyh'+('bd' if bold else '')+'.ttc',size)
        pen.text((x,y),str(text),font=font,fill=color)
    write(36,22,'兔白花字   /   '+('动画抽帧' if motion else '看图前后对照'),42,bold=True)
    write(1050,38,f"实况吐槽    120 句    /    选中 {len(items)} 句",26,'#90DCCF')
    labels = ['进场   5%','停留   50%','退场   95%'] if motion else ['程序检查后','模型看图后']
    cell = (width-84)//len(labels)
    for j,label in enumerate(labels):
        write(38+j*(cell+12),99,label,25,'#ADB9D2',True)
    for i,item in enumerate(items):
        y = 156+i*height
        n=item['id']
        row=source[n-1]
        m,s=divmod(row['start'],60)
        write(38,y,f'{m:02d}:{s:02d}',26,'#86DFCC',True)
        write(146,y,row['text'].replace(item['word'],'【'+item['word']+'】',1),27,bold=True)
        write(822,y,item['reason'],22,'#C9D1E4')
        for j,key in enumerate((5,'after',95) if motion else ('before','after')):
            pic = Image.open(folder/f'live-{n}-{key}.png')
            pic.thumbnail((cell,cell*9//16),Image.Resampling.LANCZOS)
            board.paste(pic,(36+j*(cell+12),y+54))
        pen.line((36,y+height-20,1564,y+height-20),fill='#364257')
    board.save(OUT/('動畫抽幀.jpg' if motion else '花字總覽.jpg'),quality=94)
    board.thumbnail((850,5000))
    board.save(folder/('motion.jpg' if motion else 'check.jpg'),quality=88)


if __name__=='__main__':
    for choice in (False,True):
        sheet(OUT/sys.argv[1],choice)

