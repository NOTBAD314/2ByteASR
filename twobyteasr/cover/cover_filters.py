"""Source-space, non-destructive photographic grades and local brush strokes."""
import math

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from .cover_blend_styles import number, pil_image, qt_image


FILTERS = {'exposure': ('曝光 EV', -3, 3), 'contrast': ('对比度', -100, 100),
           'saturation': ('饱和度', -100, 100), 'temperature': ('色温', -100, 100),
           'vignette': ('暗角', 0, 100), 'blur': ('高斯虚化 px', 0, 40), 'sharpen': ('锐化', 0, 100)}


def _stroke(image, stroke):
    width, height = image.size
    radius = max(1, round(min(width,height)*number(stroke.get('radius'), .04, .0001, 1)))
    points = [(min(width-1,round(x*(width-1))),min(height-1,round(y*(height-1)))) for x,y in stroke['points']]
    if not points:
        return
    cell = max(2, round(radius*.65))
    left = max(0,(min(x for x,y in points)-radius-cell)//cell*cell)
    top = max(0,(min(y for x,y in points)-radius-cell)//cell*cell)
    right = min(width, (math.ceil((max(x for x,y in points)+radius+cell+1)/cell))*cell)
    bottom = min(height,(math.ceil((max(y for x,y in points)+radius+cell+1)/cell))*cell)
    tile = image.crop((left,top,right,bottom))
    mask = Image.new('L',tile.size)
    draw = ImageDraw.Draw(mask)
    local = [(x-left,y-top) for x,y in points]
    if len(local)>1:
        draw.line(local,fill=255,width=2*radius+1,joint='curve')
    for x,y in (local[0],local[-1]):
        draw.ellipse((x-radius,y-radius,x+radius,y+radius),fill=255)
    if stroke['tool']=='mosaic':
        padded = (math.ceil(tile.width/cell)*cell,math.ceil(tile.height/cell)*cell)
        small = tile.resize((padded[0]//cell,padded[1]//cell),Image.Resampling.BOX)
        effect = small.resize(padded,Image.Resampling.NEAREST).crop((0,0,*tile.size))
    else:
        dx,dy = local[-1][0]-local[0][0],local[-1][1]-local[0][1]
        scale = min(1,radius/max(1,math.hypot(dx,dy)))
        blurred = tile.filter(ImageFilter.GaussianBlur(max(1,radius*.28)))
        effect = blurred.copy()
        effect.paste(blurred,(round(dx*scale),round(dy*scale)))
    image.paste(effect,(left,top),mask)


def apply_filters(source, filters, strokes=(), *, pixel_scale=1):
    values = {key:number(filters.get(key),0,low,high) for key,(_,low,high) in FILTERS.items()}
    if not any(values.values()) and not strokes:
        return source
    original = pil_image(source)
    rgb, alpha = original.convert('RGB'), original.getchannel('A')
    if values['exposure'] or values['temperature']:
        gain, warmth = 2**values['exposure'], values['temperature']/100
        table = [max(0,min(255,round(i*gain*factor))) for factor in (1+.32*warmth,1,1-.32*warmth) for i in range(256)]
        rgb = rgb.point(table)
    if values['contrast']:
        rgb = ImageEnhance.Contrast(rgb).enhance(1+values['contrast']/100)
    if values['saturation']:
        rgb = ImageEnhance.Color(rgb).enhance(1+values['saturation']/100)
    if values['vignette']:
        pixels = np.array(rgb)
        xs = np.linspace(-1,1,rgb.width,dtype='float32')[None,:]**2
        ys = np.linspace(-1,1,rgb.height,dtype='float32')**2
        for row in range(0,rgb.height,128):
            block = pixels[row:row+128]
            gain = 1-values['vignette']*.009*np.clip((xs+ys[row:row+128,None]-.12)/1.88,0,1)
            block[:] = np.rint(block*gain[:,:,None]).astype('uint8')
        rgb = Image.fromarray(pixels)
    if values['blur']:
        rgb.putalpha(alpha)
        blurred = rgb.convert('RGBa').filter(ImageFilter.GaussianBlur(values['blur']*pixel_scale)).convert('RGBA')
        rgb,alpha = blurred.convert('RGB'),blurred.getchannel('A')
    if values['sharpen']:
        rgb = rgb.filter(ImageFilter.UnsharpMask(radius=max(.5,1.7*pixel_scale),percent=round(values['sharpen']*3),threshold=1))
    for stroke in strokes:
        _stroke(rgb,stroke)
    rgb.putalpha(alpha)
    return qt_image(rgb)
