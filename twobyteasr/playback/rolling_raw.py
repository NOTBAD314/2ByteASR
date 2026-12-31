"""Packetize a color-tagged, independently displayable planar picture and its interleaved PCM."""
from fractions import Fraction

from .rolling_preview import SAMPLE_RATE


def _element_size(size):
    # EBML size VINT reserves the all-ones value for unknown length.
    width = max(1, (size.bit_length()+6)//7)
    if size == (1 << (7*width))-1:
        width += 1
    return ((1 << (7*width)) | size).to_bytes(width, "big")


def _uint(value):
    return value.to_bytes(max(1,(value.bit_length()+7)//8),"big")


class RawMux:
    def __init__(self, out, width, height, fps, embedded_audio):
        self.out = out
        self.target = None
        self.cadence = Fraction(1, fps)
        self.video = out.add_stream("rawvideo", rate=fps)
        self.video.width, self.video.height, self.video.pix_fmt = width, height, "yuv420p"
        codec = self.video.codec_context
        codec.colorspace = codec.color_range = codec.color_trc = codec.color_primaries = 1
        self.video.time_base = self.cadence
        self.audio = None
        if embedded_audio:
            self.audio = out.add_stream("pcm_f32le", rate=SAMPLE_RATE)
            self.audio.layout = "stereo"
            self.audio.time_base = Fraction(1, SAMPLE_RATE)
        self.last_key = self.pixels = self.last_frame = None

    @classmethod
    def live_video(cls, target, width, height, fps):
        """libavformat supplies the track/colour header. Close one raw EBML
        Cluster per credited picture so the last frame never waits in the
        Matroska muxer's cluster until the *following* source PTS arrives.
        """
        import av
        import io
        header = io.BytesIO()
        with av.open(header,"w",format="matroska",options={"live":"1","write_crc32":"0"}) as output:
            writer = cls(output,width,height,fps,False)
            output.start_encoding()
            data = header.getvalue()
        if not data.startswith(bytes.fromhex("1a45dfa3")):
            raise ValueError("missing live Matroska track header")
        target.write(data)
        writer.target,writer.out,writer.video = target,None,None
        return writer

    def _write_cluster(self, sample, step):
        # Libavformat's Matroska TimestampScale is 1,000,000 ns. Track 1
        # has no references. The BlockDuration makes its presentation explicit.
        ms = round(sample/48)
        stamp = _uint(ms)
        duration = _uint(max(1,round((sample+step)/48)-ms))
        timecode = b"\xe7"+_element_size(len(stamp))+stamp
        length = self.pixels.nbytes
        block = b"\xa1"+_element_size(length+4)+b"\x81\x00\x00\x00"
        dur = b"\x9b"+_element_size(len(duration))+duration
        group = b"\xa0"+_element_size(len(dur)+len(block)+length)+dur+block
        cluster = b"\x1f\x43\xb6\x75"+_element_size(len(timecode)+len(group)+length)
        self.target.write(cluster+timecode+group)
        self.target.write(memoryview(self.pixels).cast("B"))

    @staticmethod
    def packet(stream, buffer, pts, duration, time_base):
        import av
        packet = av.Packet(buffer)
        packet.stream = stream
        packet.pts = packet.dts = pts
        packet.duration = duration
        packet.time_base = time_base
        packet.is_keyframe = True
        return packet

    def picture(self, p, transport, step, *, repeat=True):
        key = (p.project_id, p.revision, p.media_id, p.stream_id, p.source_pts, p.time_base)
        if key == self.last_key and not repeat:
            # The sample clock continues at 48 kHz. Its next 60 Hz tick can
            # still belong to the same 24/30 fps source picture.
            return False
        if key != self.last_key:
            # Matroska carries the normalized limited-range BT.709 matrix,
            # unlike raw YUV in NUT. For a repeated source PTS reuse its bytes.
            self.last_frame = p.frame
            self.pixels = p.frame.to_ndarray(format="yuv420p")
            self.last_key = key
        if self.target is not None:
            self._write_cluster(transport,step)
        else:
            self.out.mux(self.packet(self.video, self.pixels, transport//step, 1, self.cadence))
        return True

    def sound(self, block, transport):
        import numpy as np
        data = block.audio[0].pcm if len(block.audio) == 1 else np.concatenate([s.pcm for s in block.audio], axis=1)
        pcm = np.ascontiguousarray(data.T, dtype="<f4")
        if self.audio is not None:
            self.out.mux(self.packet(self.audio, pcm, transport, len(pcm), Fraction(1, SAMPLE_RATE)))
        return pcm

    def signature(self):
        from PIL import Image
        from .video_decode_worker import EXACT
        rgb = Image.fromarray(self.last_frame.to_ndarray(format="rgb24", src_colorspace="ITU709", src_color_range="MPEG", interpolation=EXACT))
        return rgb.crop((0, rgb.height//8, rgb.width, rgb.height)).resize((32, 18), Image.Resampling.BOX).tobytes().hex()
