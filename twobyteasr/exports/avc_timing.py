"""Remove obsolete transport HRD from closed progressive NVENC GOPs in MP4.

Presentation and decode timing are carried by stts/ctts. Slice data, PPS,
reference limits, aspect, colour and VUI frame timing must remain identical.
"""
import re
from .smart_gop import GopUnavailable


def _require(ok):
    if not ok:
        raise GopUnavailable('不支持的 AVC 缓冲模型或参数集')


def _rbsp(data):
    return re.sub(b'\0\0\x03(?=[\0-\x03])', b'\0\0', data)


def _escape(data):
    out = bytearray()
    for x in data:
        if x <= 3 and out[-2:] == b'\0\0':
            out.append(3)
        out.append(x)
    return bytes(out)


def transport_free(config):
    """Narrow allow-list: one Main/High 4:2:0 SPS/PPS, progressive POC0, one NAL HRD."""
    _require(config[0] == 1 and config[1] in (77, 100) and config[4:6] == b'\xff\xe1')
    n = int.from_bytes(config[6:8], 'big')
    sps = config[8:8+n]
    suffix = config[8+n:]
    _require(sps[:4] == b'\x67'+config[1:4] and suffix[:1] == b'\x01')
    raw = _rbsp(sps[1:])
    bits = ''.join(f'{x:08b}' for x in raw)
    cursor = 24

    def take(count=1):
        nonlocal cursor
        cursor += count
        _require(cursor <= len(bits))
        return int(bits[cursor-count:cursor], 2)

    def ue():
        k = 0
        while not take():
            k += 1
            _require(k <= 31)
        return (1 << k) - 1 + (take(k) if k else 0)

    _require(ue() == 0)
    if config[1] == 100:
        _require(ue() == 1 and ue() == 0 and ue() == 0 and take(2) == 0)
    ue()  # frame_num
    _require(ue() == 0)
    ue()  # pic_order_cnt_lsb
    ue()  # max_num_ref_frames
    take()
    ue()
    ue()
    _require(take() == 1)
    take()
    if take():
        for _ in range(4):
            ue()
    _require(take() == 1)
    if take() and take(8) == 255:
        take(32)
    if take():
        take()
    if take():
        take(4)
        if take():
            take(24)
    if take():
        ue()
        ue()
    _require(take() == 1)
    take(65)
    start = cursor
    _require(take() == 1 and ue() == 0)
    take(8)
    ue()
    ue()
    take()
    _require(take(5) == 23 and take(5) == 15 and take(5) == 5)
    take(5)
    _require(take(3) == 1)  # no VCL HRD, no low delay, pic_struct_present
    # No HRD and no picture-timing SEI. Preserve restriction flags and trailing stop bit.
    suffix_bits = bits[cursor:]
    if config[1] == 77:
        # OBS Main emits no VUI bitstream restriction. Avoid advertising
        # encoder-specific limits on the resulting mixed stream. The actual
        # profile, level, reference count, POC and PPS still match exactly.
        if take():
            take()
            for _ in range(6):
                ue()
        _require(bits[cursor:].rstrip('0') == '1')
        suffix_bits = '01'
    result = (bits[:start] + '000' + suffix_bits).rstrip('0')
    result += '0' * (-len(result) % 8)
    data = _escape(int(result, 2).to_bytes(len(result)//8, 'big'))
    sps = b'\x67' + data
    return config[:6] + len(sps).to_bytes(2, 'big') + sps + suffix


def annex_units(data):
    units = re.split(b'\0\0\0?\x01', data)
    _require(len(units) > 1 and not units[0] and all(units[1:]))
    return units[1:]


def encoder_config(encoder):
    sps, pps = annex_units(encoder.extradata)
    _require(sps[0] == 103 and pps[0] == 104)
    return (b'\x01'+sps[1:4]+b'\xff\xe1'+len(sps).to_bytes(2, 'big')+sps+
            b'\x01'+len(pps).to_bytes(2, 'big')+pps+(bytes.fromhex('fdf8f800') if sps[1] == 100 else b''))


def units(data):
    offset = 0
    while offset < len(data):
        n = int.from_bytes(data[offset:offset+4], 'big')
        offset += 4
        _require(n and offset+n <= len(data))
        yield data[offset:offset+n]
        offset += n


def strip_transport(packet, config, *, annex=False):
    import av
    _require(not packet.is_discard and not packet.is_corrupt and not packet.has_sidedata('new_extradata'))
    payload = bytes(packet)
    output = bytearray()
    for nal in (annex_units(payload) if annex else units(payload)):
        kind = nal[0] & 31
        if kind in (7, 8):
            length = int.from_bytes(config[6:8], 'big')
            pos = 6 if kind == 7 else 9+length
            _require(config[pos:pos+2+len(nal)] == len(nal).to_bytes(2, 'big')+nal)
            continue
        if kind == 6:
            sei = _rbsp(nal[1:])
            if sei[:1] in (b'\0', b'\x01'):
                _require(sei[-1] == 128 and len(sei) == sei[1]+3)
                if sei[0] == 1:
                    _require(sei[1] == 4 and not sei[4] & 3 and sei[5:] == b'\x10\x80')
                else:
                    _require(sei[1] == 7)
                continue
            _require(sei[:1] == b'\x05' and len(sei) == sei[1]+3)
        output.extend(len(nal).to_bytes(4, 'big'))
        output.extend(nal)
    result = av.Packet(output)
    result.is_keyframe = packet.is_keyframe
    return result
