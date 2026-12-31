"""Private persistent QC process. Heavy Python rules never share the GUI GIL.

The length-prefixed pickle protocol is ONLY between this app and its own child
over inherited anonymous pipes; it is never used for files or network input.
"""
from __future__ import annotations
import io
import pickle
import struct
import sys
import time
import zlib

MAX_PACKET=64*1024*1024
# Keep the existing pipe budget. Long ASR projects contain large immutable
# evidence blobs; compress them on the IPC actor instead of falling back to
# full-project Python QC on the GUI thread. Expansion is bounded separately.
MAX_UNCOMPRESSED=256*1024*1024
COMPRESSED=1 << 31

class _Frames(io.BytesIO):
    """Takes a pickle frame by frame: a call in Python between two of them lets the window run."""
    resume = 0.0

    def write(self, data):
        if time.perf_counter() - self.resume >= .004:
            time.sleep(.001)
            self.resume = time.perf_counter()
        return super().write(data)


def write_packet(stream, value, *, cooperative=False):
    if cooperative:
        with _Frames() as frames:
            pickle.Pickler(frames,protocol=5).dump(value)
            payload=frames.getvalue()
    else:
        payload=pickle.dumps(value,protocol=5)
    if len(payload)>MAX_UNCOMPRESSED:raise ValueError('QC snapshot exceeds bounded expansion capacity')
    flag=0
    if len(payload)>MAX_PACKET:
        payload=zlib.compress(payload,level=1)
        flag=COMPRESSED
    if len(payload)>MAX_PACKET:raise ValueError('QC snapshot exceeds bounded packet capacity')
    stream.write(struct.pack('<I',len(payload)|flag));stream.write(payload);stream.flush()

class _ReplyReader(io.BytesIO):
    """Let the UI run between protocol-5 frames of a large worker reply."""
    def __init__(self, data):
        super().__init__(data)
        self.resume = time.perf_counter()

    def read(self, size=-1):
        if time.perf_counter() - self.resume >= .004:
            # sleep(0) on Windows can immediately reacquire the lock.
            time.sleep(.001)
            self.resume = time.perf_counter()
        return super().read(size)


def read_packet(stream, *, cooperative=False, discard_if=None):
    header=stream.read(4)
    if not header:raise EOFError('QC process pipe closed')
    if len(header)!=4:raise EOFError('incomplete QC header')
    packed=struct.unpack('<I',header)[0]
    compressed=bool(packed & COMPRESSED)
    length=packed & ~COMPRESSED
    if length>MAX_PACKET:raise ValueError('invalid QC packet size')
    data=bytearray()
    while len(data)<length:
        part=stream.read(length-len(data))
        if not part:raise EOFError('incomplete QC payload')
        data.extend(part)
    # Drain the entire frame first. The next request must read its own
    # header even if a large previous result is no longer useful.
    if discard_if is not None and discard_if(length):
        return None
    if compressed:
        decoder=zlib.decompressobj()
        data=decoder.decompress(data,MAX_UNCOMPRESSED+1)
        if (len(data)>MAX_UNCOMPRESSED or decoder.unconsumed_tail
                or not decoder.eof or decoder.unused_data):
            raise ValueError('invalid or oversized compressed QC packet')
    # Only the receiving IPC thread shares its interpreter with the GUI.
    # A single loads() held it for >200 ms on a 6,000-line QC result.
    if cooperative and len(data) >= 256 * 1024:
        with _ReplyReader(data) as reader:
            return pickle.load(reader)
    return pickle.loads(data)

def evaluate(snapshot, config, terminology):
    from ..projects.studio_project import SubtitleProject
    from .studio_qc import SubtitleQCEngine, QCResult
    began=time.perf_counter()
    project=SubtitleProject.from_dict(snapshot.to_payload(),owned=True)
    engine=SubtitleQCEngine(config)
    context=engine.build_context(project,terminology=terminology)
    result=QCResult(engine.evaluate_cues(context,context.ordered))
    # The list's calibrated source/translation issues are part of initial QC
    # preparation too. Building thousands of them in the ready callback froze
    # the GUI for seconds even though the rule scan itself was on this child.
    project._qc_result=result
    from .current_issues import prepare_issue_cache
    prepared=prepare_issue_cache(project)
    from .studio_review import review_risks_from_qc
    prepared['review_risks'] = {key:risk.to_dict() for key,risk in review_risks_from_qc(result).items()}
    prepared['evidence_index']=context.evidence_index.compact() if context.evidence_index is not None else None
    return {'result':result,'issue_cache':prepared,'compute_ms':(time.perf_counter()-began)*1000}

def warm(_):
    from . import studio_qc
    return True


def resident_packet(packet):
    """``packet``: the revision, its configuration and terminology as the resident pipe carries them. That pipe
    sends the opened document once and then only what each revision changed: 25 MB for every edit otherwise.
    The reply keeps the size limits of the dedicated pipe."""
    from io import BytesIO
    import os
    result=evaluate(*packet)
    result['pid']=os.getpid()
    out=BytesIO()
    write_packet(out,result)
    return out.getvalue()


def main():
    source=sys.stdin.buffer;target=sys.stdout.buffer
    while True:
        try:request=read_packet(source)
        except EOFError:return 0
        try:response=evaluate(*request)
        except Exception as error:response={'error':f'{type(error).__name__}: {error}'}
        write_packet(target,response)

if __name__=='__main__':raise SystemExit(main())
