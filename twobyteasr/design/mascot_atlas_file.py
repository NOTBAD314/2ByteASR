"""Lossless, DPR-specific copies of the authored rig at its common workbench sizes."""
import hashlib
import json
import math
import sys
from zipfile import BadZipFile, ZipFile

from PySide6.QtCore import Qt, qVersion
from PySide6.QtGui import QImage


HEIGHTS = (96, 150, 170)  # editor, resident/loading and project library
RATIOS = (1.0, 1.25, 1.75, 2.0)
BANK = 'prepared-atlases.zip'


def layer_names(rig):
    return sorted({name for layer in rig['layers'] for name in (layer.get('img'),layer.get('mask')) if name})


def source_digest(root, names):
    digest = hashlib.sha256()
    for name in ['rig.json','alpha-bounds.json',*names]:
        digest.update(name.encode('utf8') + b'\0')
        digest.update(hashlib.sha256((root/name).read_bytes()).digest())
    return digest.hexdigest()


def scale_layer(source, box, factor):
    image = source.scaled(max(1,round(source.width()*factor)),max(1,round(source.height()*factor)),
                          Qt.AspectRatioMode.IgnoreAspectRatio,Qt.TransformationMode.SmoothTransformation)
    if not box:
        return image,0,0
    sx,sy = image.width()/source.width(),image.height()/source.height()
    left,top = max(0,math.floor(box[0]*sx)-4),max(0,math.floor(box[1]*sy)-4)
    right,bottom = min(image.width(),math.ceil(box[2]*sx)+4),min(image.height(),math.ceil(box[3]*sy)+4)
    return image.copy(left,top,max(1,right-left),max(1,bottom-top)),left,top


def load_prepared(root, rig, height, ratio, budget):
    if height not in HEIGHTS or ratio not in RATIOS:
        return None
    key=f'{height}@{ratio:g}'
    try:
        with ZipFile(root/BANK) as bank:
            if bank.getinfo('manifest.json').file_size>256*1024:
                return None
            manifest=json.loads(bank.read('manifest.json'))
            names=layer_names(rig)
            if (manifest['version']!=1 or manifest['qt']!=qVersion() or manifest['byte_order']!=sys.byteorder
                    or manifest['source_sha256']!=source_digest(root,names)):
                return None
            rows=manifest['sizes'][key]
            if sorted(rows)!=names:
                return None
            if any(len(row)!=4 or any(type(value) is not int for value in row)
                   or min(row[:2])<=0 or min(row[2:])<0 for row in rows.values()):
                return None
            size=bank.getinfo(key+'.bgra').file_size
            if not 0<size<=budget or sum(row[0]*row[1]*4 for row in rows.values())!=size:
                return None
            pixels=memoryview(bank.read(key+'.bgra'))
        images,offsets={},{}
        offset=0
        for name in names:
            w,h,left,top=rows[name]
            stop=offset+w*h*4
            image=QImage(pixels[offset:stop],w,h,w*4,QImage.Format.Format_ARGB32_Premultiplied).copy()
            if image.isNull():
                return None
            image.setDevicePixelRatio(ratio)
            images[name]=image
            offsets[name]=(left/ratio,top/ratio)
            offset=stop
        return images,offsets
    except (BadZipFile, OSError, ValueError, KeyError, TypeError, OverflowError):
        return None
