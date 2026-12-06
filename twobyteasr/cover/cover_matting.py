"""Offline subject extraction; model weights and runtime are optional."""
from copy import deepcopy
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .cover_document import new_id


MODEL_LINKS = {'BiRefNet': 'https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-general-epoch_244.onnx',
               'RMBG-1.4': 'https://huggingface.co/briaai/RMBG-1.4/tree/main/onnx',
               'U2Net': 'https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx'}


@dataclass(frozen=True)
class MatteModel:
    family: str
    path: Path


def discover_models(directories):
    found = {}
    for directory in directories:
        root = Path(directory)
        if not root.is_dir():
            continue
        for pattern in ('*.onnx','*/*.onnx','*/onnx/*.onnx'):
            for path in root.glob(pattern):
                name = (root.name+'/'+path.relative_to(root).as_posix()).lower()
                family = next((family for token,family in [('birefnet','BiRefNet'),('rmbg','RMBG-1.4'),('u2net','U2Net')]
                               if token in name),None)
                if family and path.is_file():
                    found[path] = MatteModel(family,path)
    return sorted(found.values(),key=lambda model:(list(MODEL_LINKS).index(model.family),str(model.path)))


def _inference(image,model,session):
    tensor = session.get_inputs()[0]
    default = 320 if model.family=='U2Net' else 1024
    height,width = [value if isinstance(value,int) and value>0 else default for value in tensor.shape[-2:]]
    if not (1<=height<=2048 and 1<=width<=2048):
        raise ValueError('不支持的模型输入尺寸')
    data = np.asarray(image.convert('RGB').resize((width,height),Image.Resampling.LANCZOS),dtype=np.float32)
    if model.family=='RMBG-1.4':
        data = data/255-.5
    else:
        data /= max(1.,float(data.max()))
        data = (data-np.array([.485,.456,.406],dtype=np.float32))/np.array([.229,.224,.225],dtype=np.float32)
    output = session.get_outputs()[0].name
    mask = np.asarray(session.run([output],{tensor.name:np.ascontiguousarray(data.transpose(2,0,1)[None])})[0],dtype=np.float32).squeeze()
    if mask.ndim!=2 or not np.isfinite(mask).all():
        raise ValueError('模型未返回有效的二维遮罩')
    if model.family=='BiRefNet' or mask.min()<0 or mask.max()>1:
        mask = 1/(1+np.exp(-np.clip(mask,-80,80)))
    low,high = mask.min(),mask.max()
    if high-low>1e-6:
        mask = (mask-low)/(high-low)
    return Image.fromarray(np.rint(255*mask).astype('uint8')).resize(image.size,Image.Resampling.LANCZOS)


def fallback_mask(image):
    small = image.convert('RGB')
    small.thumbnail((512,512),Image.Resampling.BILINEAR)
    pixels = np.asarray(small,dtype=np.float32)
    edges = [pixels[0],pixels[-1],pixels[:,0],pixels[:,-1]]
    colors = [np.median(section,axis=0) for edge in edges for section in np.array_split(edge,min(4,len(edge)))]
    distance = np.full(pixels.shape[:2],np.inf,dtype=np.float32)
    for color in colors:
        np.minimum(distance,np.sum((pixels-color)**2,axis=2),out=distance)
    border = np.concatenate([distance[0],distance[-1],distance[:,0],distance[:,-1]])
    tolerance = np.clip(np.percentile(border,80)**.5+16,22,70)
    barrier = Image.new('L',(small.width+2,small.height+2))
    barrier.paste(Image.fromarray((distance>tolerance**2).astype('uint8')*255),(1,1))
    ImageDraw.floodfill(barrier,(0,0),128)
    mask = barrier.crop((1,1,small.width+1,small.height+1)).point(lambda level:0 if level==128 else 255)
    bounds = mask.getbbox()
    if not bounds or mask.histogram()[255] < small.width*small.height*.01:
        mask = Image.new('L',small.size)
        ImageDraw.Draw(mask).ellipse((small.width*.12,small.height*.035,small.width*.88,small.height*.98),fill=255)
        mode = '中心羽化近似（边缘缺少色差）'
    else:
        mode = '边缘连通色度分割'
    return mask.filter(ImageFilter.GaussianBlur(.8)).resize(image.size,Image.Resampling.BILINEAR),mode


def extract_subject(image, models=(), session_factory=None):
    image = image.convert('RGBA')
    alpha = image.getchannel('A')
    if alpha.getextrema()[0]==0 and alpha.histogram()[0] > image.width*image.height*.03:
        return image,'沿用素材透明通道'
    reasons = []
    mask = None
    for model in models:
        try:
            if session_factory is None:
                import onnxruntime as ort
                options = ort.SessionOptions()
                options.intra_op_num_threads = 2
                session = ort.InferenceSession(str(model.path),sess_options=options,providers=['CPUExecutionProvider'])
            else:
                session = session_factory(model)
            mask = _inference(image,model,session)
            method = model.family+' · 本机 ONNX'
            break
        except ImportError:
            reasons.append('未安装 ONNX Runtime')
            break
        except Exception as exc:
            reasons.append(model.family+' '+type(exc).__name__)
    if mask is None:
        mask,mode = fallback_mask(image)
        method = '内置回退 · '+mode+'（'+('；'.join(reasons) or '未找到 ONNX 权重')+'）'
    image.putalpha(ImageChops.multiply(alpha,mask))
    return image,method


def png_bytes(image):
    stream = BytesIO()
    image.save(stream,format='PNG',compress_level=3)
    return stream.getvalue()


def create_foreground(doc,source_id,data):
    source = doc.layer(source_id)
    if source is None or source.kind!='image':
        raise ValueError('底图已更换，未插入过期的前景。')
    layer = deepcopy(source)
    layer.id,layer.name = new_id(),'主体 · '+source.name
    layer.asset = doc.add_asset(data,'主体.png')
    layer.visible,layer.locked = True,False
    for key in ('group','blend_mode'):
        layer.style.pop(key,None)
    if 'filters' in layer.style:
        layer.style['filters'].pop('blur',None)
    doc.layers.append(layer)
    return layer
