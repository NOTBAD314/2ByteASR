"""Compare a sampled live full-canvas picture to the persisted block in diagnostic mode."""
from pathlib import Path
import json
import math
import os
from threading import Thread
import uuid
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage


def compare(path,index,live,*,details=False):
    import av
    with av.open(path,timeout=(3.,3.)) as source:
        stream=source.streams.video[0]
        # Blocks start on their first frame and contain at most sixty frames.
        frame=next(frame for i,frame in enumerate(source.decode(stream)) if i==index)
        if str(path).endswith('.preview.mkv'):
            from .video_decode_worker import EXACT
            frame=frame.reformat(format='bgra',src_colorspace='ITU709',src_color_range='MPEG',dst_color_range='JPEG',interpolation=EXACT)
        data=frame.to_ndarray(format='bgra')
        picture=QImage(data.data,frame.width,frame.height,data.strides[0],QImage.Format_ARGB32)
        if picture.size()!=live.size():
            picture=picture.scaled(live.size(),Qt.IgnoreAspectRatio,Qt.SmoothTransformation)
        def rgb(image):
            image=image.convertToFormat(QImage.Format_ARGB32)
            return np.frombuffer(image.constBits(),np.uint8).reshape(image.height(),image.width(),4)[...,:3].astype(np.float32)
        delta=rgb(live)-rgb(picture)
        mse=float(np.mean(delta*delta))
        metrics=float(np.abs(delta).mean()),10*math.log10(255**2/mse) if mse else math.inf
        return (*metrics,float(np.abs(delta).max())) if details else metrics


def acceptable(profile,encoder,mean,psnr,maximum):
    if profile=='exact':return mean<=1 and psnr>=45
    # Measured on RGB from 1080p60 grain. Reject isolated coloured edge damage too.
    avg,peak=(4,48) if encoder=='hevc_nvenc' else (5,64)
    return mean<=avg and maximum<=peak


def verify(worker, state, moment, image):
    value=state.get('verify_block')
    if not value or not state['base'] or state['size']!=(image.width(),image.height()):
        return
    path,key,first,frames,fps,token,notify=value
    index=round(moment*fps/1000)-first
    if index<0 or index>=frames or index%30 or token.is_set() or getattr(worker,'_verify_busy',False):
        return
    if getattr(worker,'_last_verified',None)==(token,key,index):
        return
    worker._last_verified=token,key,index
    worker._verify_busy=True
    held=QImage(image)
    def check():
        try:
            mean,psnr,peak=compare(path,index,held,details=True)
            if not token.is_set():
                notify(token,key,mean,psnr,peak)
        except (OSError,ValueError,RuntimeError,StopIteration):
            if not token.is_set():notify(token,key,255.,0.,255.)
        finally:
            worker._verify_busy=False
    Thread(target=check,daemon=True,name='verify-preview-block').start()


def reject_receipt(path,key):
    receipt=Path(path).with_suffix('.json')
    try:
        value=json.loads(receipt.read_bytes())
        if value.get('key')!=key:return
        value['quality_ok']=False
        temporary=receipt.with_name(uuid.uuid4().hex+'.partial')
        try:
            temporary.write_text(json.dumps(value,ensure_ascii=False),encoding='utf8')
            os.replace(temporary,receipt)
        finally:temporary.unlink(missing_ok=True)
    except (OSError,ValueError,TypeError):
        pass
