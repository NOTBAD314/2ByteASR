"""Choose a preview codec by encoding a sample and opening it with both actual decoders."""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
import os
import tempfile
import subprocess


@dataclass(frozen=True)
class Codec:
    encoder: str
    pixels: str
    options: dict
    mpv_hwdec: str = ''

    @property
    def identity(self):
        return [self.encoder,self.pixels,self.options,self.mpv_hwdec,'bt709-tv-v1']


EXACT = Codec('ffv1','bgra',{})
CANDIDATES = (
    Codec('hevc_nvenc','yuv444p',dict(preset='p1',rc='constqp',qp='16',profile='rext')),
    Codec('h264_nvenc','yuv420p',dict(preset='p1',rc='constqp',qp='18')),
    Codec('libx264','yuv420p',dict(preset='ultrafast',crf='14')),
)


def add_stream(writer,codec,width,height,rate):
    stream=writer.add_stream(codec.encoder,rate=rate)
    stream.width,stream.height,stream.pix_fmt=width,height,codec.pixels
    ctx=stream.codec_context
    ctx.gop_size=1 if codec==EXACT else 15
    ctx.max_b_frames=0
    ctx.options=dict(codec.options)
    if codec!=EXACT:
        ctx.colorspace=ctx.color_trc=ctx.color_primaries=1
        ctx.color_range=1
    return stream


def video_frame(data,codec,index):
    import av
    frame=av.VideoFrame.from_ndarray(data,format='bgra')
    if codec!=EXACT:
        frame=frame.reformat(format=codec.pixels,src_colorspace='ITU709',dst_colorspace='ITU709',
                             src_color_range='JPEG',dst_color_range='MPEG',threads=2)
        frame.colorspace=frame.color_trc=frame.color_primaries=1
        frame.color_range=1
    frame.pts=index
    return frame


def stated(info):
    """The codec an earlier ``select`` proved in this session, from the ``codec_info`` it reported; None if unknown."""
    from dataclasses import replace
    info=info or {}
    if info.get('profile')=='exact':return EXACT
    for codec in CANDIDATES:
        if codec.encoder==info.get('encoder') and info.get('hwdec'):
            return replace(codec,mpv_hwdec=info['hwdec'])
    return None


def select(profile,stop):
    if profile=='exact':
        return EXACT
    from dataclasses import replace
    import av
    import numpy as np
    from ..playback.studio_mpv import find_mpv_executable
    from ..playback.video_decode_worker import open_decoder
    from ..system.processes import run_hidden_subprocess
    mpv=find_mpv_executable() or find_mpv_executable(Path(__file__).resolve().parents[4])
    if not mpv:
        raise RuntimeError('找不到 mpv，无法核对预览档硬件解码')
    with tempfile.TemporaryDirectory(prefix='studio-codec-') as scratch:
        for codec in CANDIDATES:
            if stop():raise InterruptedError
            path=Path(scratch)/(codec.encoder+'.preview.mkv')
            try:
                with av.open(str(path),'w') as writer:
                    s=add_stream(writer,codec,256,144,Fraction(60))
                    data=np.zeros((144,256,4),np.uint8);data[...,3]=255
                    for i in range(2):
                        for pkt in s.encode(video_frame(data,codec,i)):writer.mux(pkt)
                    for pkt in s.encode():writer.mux(pkt)
                decoder,_,receipt=open_decoder(str(path),'auto')
                decoder.close()
                backend=receipt['backend']
                if backend=='libavcodec-process':continue
                hw={'nvdec-process':'nvdec-copy','d3d11va-process':'d3d11va-copy',
                    'vaapi-process':'vaapi-copy','videotoolbox-process':'videotoolbox-copy'}[backend]
                p=run_hidden_subprocess([str(mpv),'--no-config','--load-scripts=no','--vo=null','--ao=null',
                        '--untimed','--frames=2','--msg-level=vd=debug','--hwdec='+hw,str(path)],
                        purpose='preview hardware decode probe',capture_output=True,timeout=6)
                if p.returncode==0 and ('Using hardware decoding ('+hw+')').encode() in p.stdout+p.stderr:
                    return replace(codec,mpv_hwdec=hw)
            except (OSError,RuntimeError,ValueError,KeyError,subprocess.TimeoutExpired):
                continue
    raise RuntimeError('预览档没有可用的硬件解码组合，可切换到精确档')
