"""Local, deterministic extraction. No network access, EXIF or project data."""
import base64
from colorsys import rgb_to_hsv
import hashlib
import io
from PIL import Image


def swatches(image):
    # Retain highlights and saturated minority hues even on dark screenshots.
    tile=image.convert('RGB')
    tile.thumbnail((320,320),Image.Resampling.BOX)
    indexed=tile.quantize(40,method=Image.Quantize.MEDIANCUT,dither=Image.Dither.NONE)
    palette=indexed.getpalette()
    table=[]
    for count,k in sorted(indexed.getcolors(),reverse=True):
        rgb=tuple(palette[3*k:3*k+3])
        h,s,v=rgb_to_hsv(*(x/255 for x in rgb))
        table.append((count,rgb,h,s,v))
    def diverse(candidates,chosen,n,delta):
        for _,rgb,*_ in candidates:
            if all(sum((x-y)**2 for x,y in zip(rgb,other))>=delta**2 for other in chosen):
                chosen.append(rgb)
                if len(chosen)>=n:break
    chosen=[]
    diverse(table,chosen,3,55)
    saturated=sorted(table,key=lambda t:t[3]*t[4]*t[0]**.19,reverse=True)
    diverse(saturated,chosen,7,54)
    diverse(sorted(table,key=lambda t:sum(t[1]),reverse=True),chosen,8,32)
    # Fine reflective trim can occupy less than one median-cut bucket.
    # Preserve up to four high-chroma hue minorities, selecting a real
    # sample nearest to each cluster median rather than inventing a hue.
    from collections import defaultdict
    groups=defaultdict(list)
    for rgb in (tile.get_flattened_data() if hasattr(tile,'get_flattened_data') else tile.getdata()):
        h,s,v=rgb_to_hsv(*(x/255 for x in rgb))
        if s>.28 and v>.57:
            groups[int(h*12)].append(rgb)
    for group in sorted(groups.values(),key=len,reverse=True):
        if len(group)<max(4,tile.width*tile.height*.001):continue
        if len(chosen)>=12:break
        sample=sorted(group)[len(group)//2]
        if all(sum((x-y)**2 for x,y in zip(sample,other))>=42**2 for other in chosen):
            chosen.append(sample)
    return ['#'+bytes(rgb).hex().upper() for rgb in chosen]


def card(image,origin):
    buf=io.BytesIO()
    thumb=image.convert('RGB')
    thumb.info.clear()
    thumb.thumbnail((240,240),Image.Resampling.LANCZOS)
    thumb.save(buf,format='PNG')
    raw=buf.getvalue()
    return dict(origin=origin,source_url=image.info.get('source_url','') if origin=='public' else '',
                page_url=image.info.get('page_url','') if origin=='public' else '',
                width=image.width,height=image.height,palette=swatches(image),
                sha256=hashlib.sha256(raw).hexdigest(),png=base64.b64encode(raw).decode('ascii'))


def publish(images,origin,research,brief):
    cards=[card(im,origin) for im in images]
    research['thumbnails']=cards
    brief['visual_palette']=[r['palette'] for r in cards]
    brief['reference_origin']='用户本次选图' if origin=='user' else '查证页面中的公开参考图'
    return cards
