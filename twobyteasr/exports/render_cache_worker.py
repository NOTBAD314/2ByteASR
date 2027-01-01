"""Low-priority, isolated work-area renderer. A receipt is the commit marker."""
from __future__ import annotations

from contextlib import nullcontext, ExitStack
from fractions import Fraction
import json
import os
from pathlib import Path
import sys
import time
import uuid

from .render_cache_codec import EXACT, Codec, add_stream, video_frame, select, stated
from .render_chunks import chunks, engine, pictures, source_stamp
from ..system.cache_identity import digest_file


def file_stamps(program):
    return {**{a['canonical_source']:a['source_stamp'] for a in program['assets'].values()},**program.get('resources',{})}


def available(folder, key, frames, codec=EXACT):
    path = folder / key[:2] / (key+('.mkv' if codec==EXACT else '.preview.mkv'))
    try:
        note = json.loads(path.with_suffix('.json').read_bytes())
        stat=path.stat()
        if (note['version']==2 and note['key']==key and note['frames']==frames and note['quality_ok'] is True
                and note['codec']==codec.identity
                and stat.st_size==note['bytes']>0 and stat.st_mtime_ns==note['media_mtime_ns']
                and digest_file(path)==note['sha256']):
            return path
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return None


def _register_output(store, target, staged, producer):
    # Renames can change the filesystem change clock. Register the final
    # identity after releasing room()'s SQLite write lock; the staging ID
    # distinguishes our output from a file that won the publication race.
    if any(target.is_relative_to(root) for root in store.roots):
        if not store.register(target, 'render', producer=producer, published_from=staged):
            raise OSError('预渲染缓存未能登记')


def write_chunk(folder, chunk, renderer, stop, codec=EXACT, *, admit=None):
    import av
    import numpy as np
    profile=os.environ.get('TWOBYTEASR_CACHE_STAGE_LOG')
    start=time.perf_counter()
    stage={'composition_and_source_decode':0.,'conversion_and_encode':0.,'mux':0.}
    def timed(name,fn,*args):
        if not profile:return fn(*args)
        t=time.perf_counter()
        try:return fn(*args)
        finally:stage[name]+=time.perf_counter()-t
    directory = folder / chunk.key[:2]
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (chunk.key+('.mkv' if codec==EXACT else '.preview.mkv'))
    tmp = directory / (uuid.uuid4().hex+'.partial')
    note = tmp.with_suffix('.json.partial')
    program = chunk.program
    from ..storage.render_cache_space import check_output
    from ..storage.storage_service import StorageService
    store=StorageService()
    staging=ExitStack()
    try:
        for temporary in (tmp,note):staging.enter_context(store.lease(temporary))
        with av.open(str(tmp),'w', format='matroska') as writer:
            stream=add_stream(writer,codec,program['width'],program['height'],Fraction(program['fps']))
            count = 0
            images=iter(pictures(program,stop))
            while True:
                image=timed('composition_and_source_decode',next,images,None)
                if image is None:break
                if stop():
                    raise InterruptedError
                if count%15==0:
                    import shutil
                    if shutil.disk_usage(directory).free<128*1024**2:
                        from ..storage.render_cache_space import CacheFull
                        raise CacheFull('预渲染空间不足')
                data = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
                frame=timed('conversion_and_encode',video_frame,data[:, :image.width()*4].reshape(image.height(),image.width(),4),codec,count)
                for packet in timed('conversion_and_encode',stream.encode,frame):
                    timed('mux',writer.mux,packet)
                count += 1
            for packet in timed('conversion_and_encode',stream.encode):
                timed('mux',writer.mux,packet)
        if stop():
            raise InterruptedError
        if count != chunk.frames or any(source_stamp(path)!=stamp for path,stamp in file_stamps(program).items()):
            raise ValueError('渲染过程中素材已变化')
        size = tmp.stat().st_size
        receipt = dict(version=2, sha256=digest_file(tmp),
                       key=chunk.key, frames=count, bytes=size, media_mtime_ns=tmp.stat().st_mtime_ns,
                       renderer_id=renderer, quality_ok=True, codec=codec.identity,
                       created=time.time(), program=program)
        note.write_text(json.dumps(receipt,ensure_ascii=False),encoding='utf8')
        published, metadata = tmp.stat(), note.stat()
        with (admit(size+metadata.st_size,(tmp,note),(path,path.with_suffix('.json'))) if admit else nullcontext()):
            if stop():
                raise InterruptedError
            if any(source_stamp(p)!=stamp for p,stamp in file_stamps(program).items()):
                raise ValueError('渲染过程中素材已变化')
            for target in (path, path.with_suffix('.json')):
                check_output(store, target, 'studio_render_cache')
            os.replace(tmp,path)
            os.replace(note,path.with_suffix('.json'))
        _register_output(store, path, published, 'studio_render_cache')
        _register_output(store, path.with_suffix('.json'), metadata, 'studio_render_cache')
        if profile:
            with open(profile,'a',encoding='utf8') as log:
                print(json.dumps(dict(stage,frames=count,total=time.perf_counter()-start)),file=log)
        return path
    finally:
        try:
            tmp.unlink(missing_ok=True)
            note.unlink(missing_ok=True)
        finally:staging.close()


def _preview_formats(preferred):
    """A receipt describes an encoded block, never the current device."""
    from dataclasses import replace
    from .render_cache_codec import CANDIDATES
    formats = []
    if preferred and preferred != EXACT:
        formats.append(preferred)
    for candidate in CANDIDATES:
        for backend in ("nvdec-copy", "d3d11va-copy", "vaapi-copy", "videotoolbox-copy"):
            codec = replace(candidate, mpv_hwdec=backend)
            if codec not in formats:
                formats.append(codec)
    return formats


def _preview_block(root, chunk, formats, stop, files):
    """Match only receipts keyed by this exact project's frame program."""
    from dataclasses import replace
    from hashlib import sha256
    from .render_chunks import encoded
    if chunk.key:
        body = encoded(chunk.program)
        for i, codec in enumerate(formats):
            if stop():
                break
            if not i:
                key = chunk.key
            else:
                renderer = engine() + '|' + json.dumps(codec.identity, sort_keys=True)
                key = sha256(b'[' + encoded(renderer) + b',' + body + b']').hexdigest()
            if key not in files:
                continue
            path = available(root, key, chunk.frames, codec)
            if path:
                return replace(chunk, key=key), codec, path
    return chunk, formats[0], None


def run(request, output, stop, *, yield_after_block=lambda: False):
    """Report the blocks the work area already has, then render the missing ones.

    ``lookup`` (2026-12-11) only reports: after an edit or a reopen the studio takes back what is stored
    without rendering anything. A project with nothing stored gets no rows, so its time bar stays empty."""
    from ..exports.video_export import export_tracks
    from ..projects.studio_project import studio_data_root
    graph = request['graph']
    graph['fps']=str(Fraction(str(graph['fps'])).limit_denominator(100100))
    from ..timeline import parenting,camera3d,layer3d
    raw_tracks=graph['video_tracks']
    family = parenting.Family(raw_tracks,graph['media_pool'])
    cameras = [c for t in raw_tracks if t.get('enabled',True) for c in t['clips']
               if c.get('enabled',True) and camera3d.enabled(c.get('effects'))]
    def editor_ids(chunk):
        moment=chunk.first*1000/Fraction(str(graph['fps']))
        active=[row for row,_ in chunk.program['rows']]
        ids={row['id'] for row in active}
        if any(layer3d.enabled(row.get('effects')) for row in active):
            ids.update(c['id'] for c in cameras if c['timeline_in_ms']<=moment<c['timeline_out_ms'])
        tail=list(ids)
        while tail:
            link=family.parent_of(tail.pop())
            if link and link['clip_id'] not in ids:
                ids.add(link['clip_id'])
                tail.append(link['clip_id'])
        return sorted(ids)
    graph['video_tracks'] = export_tracks(graph['video_tracks'],graph['media_pool'])
    root = studio_data_root()/'render-cache'
    lookup=bool(request.get('lookup'))
    formats = []
    if lookup:
        if stop():
            return
        if request.get('profile') == 'exact':
            codec = EXACT
        else:
            formats = _preview_formats(stated(request.get('codec')))
            codec = formats[0]
    else:
        codec = select(request.get('profile','preview'),stop)
    renderer=engine() if codec==EXACT else engine()+'|'+json.dumps(codec.identity,sort_keys=True)
    tags=dict(profile='exact' if codec==EXACT else 'preview',hwdec=codec.mpv_hwdec,encoder=codec.encoder)
    # Only a session's verified codec is a valid hint for future requests.
    # A cold lookup leaves device negotiation to the follower on this machine.
    if not formats or stated(request.get('codec')) == codec:
        output(dict(codec_info=tags))
    formats_by_frame = {}
    if formats:
        # Avoid 12 failed disk opens per chunk in a long project.
        files = set()
        for receipt in root.glob('??/*.preview.json'):
            if stop():
                return
            files.add(receipt.name.removesuffix('.preview.json'))
        if not files:
            return
    pending = []
    for chunk in chunks(graph, *request['range'], renderer):
        if stop():
            return
        pending.append(chunk)
    start = request['position']*Fraction(str(graph['fps']))/1000
    slow = set(request.get('slow',()))
    pending.sort(key=lambda c: (c.first not in slow, c.first+c.frames <= start, abs(c.first-start)))
    from ..storage.render_cache_space import room, CacheFull, check_output
    budget=int(request.get('disk_gib',4))*1024**3
    keep=set()
    invalid=request.get('invalid',())
    def admit(size,ignore=(),replacing=()):
        return room(root,budget,size,keep,invalid,ignore,replacing=replacing)
    misses = []
    ready = {}
    known = []
    from ..playback.render_cache_demand import measured,estimated_cost
    bad,good=map(set,(request.get('slow_frames',()),request.get('fast_frames',())))
    costs={tuple(ids):value for ids,value in request.get('effect_costs',())}
    estimates={}
    for chunk in pending:
        if stop():
            break
        if formats:
            chunk, actual, path = _preview_block(root, chunk, formats, stop, files)
            hardware = actual.mpv_hwdec if actual == stated(request.get('codec')) else ''
            tags = dict(profile='preview', hwdec=hardware, encoder=actual.encoder)
            formats_by_frame[chunk.first] = tags
        else:
            path = available(root,chunk.key,chunk.frames,codec) if chunk.key else None
        estimate=estimates[chunk.first]=estimated_cost(chunk.program['rows'],costs)
        wanted=measured(chunk.first,chunk.frames,bad,good) is True
        row=dict(**tags,estimate=estimate,first=chunk.first, frames=chunk.frames, key=chunk.key, path=str(path) if path else '',
                 fps=graph['fps'], deps=chunk.deps, editor_ids=editor_ids(chunk), stamps=file_stamps(chunk.program))
        if lookup:known.append(row)
        else:output(row)
        if path:
            if not lookup:
                from ..storage.storage_service import touch_cache
                for file in (path,path.with_suffix('.json')):
                    touch_cache(file)
            ready[chunk.first] = chunk
            keep.add(chunk.key)
        if not path and chunk.key and not lookup and (not request.get('automatic') or wanted):
            misses.append(chunk)
    if ready:
        for row in known:output(row)
    for chunk in misses:
        if stop() or yield_after_block():
            break
        output(dict(processing=chunk.first))
        try:
            # Reclaim unused space before encoding, then admit the actual compressed length.
            with admit(1):pass
            path=write_chunk(root,chunk,renderer,stop,codec,admit=admit)
            ready[chunk.first]=chunk
            keep.add(chunk.key)
        except InterruptedError:
            break
        except CacheFull as exc:
            output(dict(error=str(exc),full=True,first=chunk.first))
            break
        except OSError as exc:
            if exc.errno==28:
                output(dict(error='预渲染空间不足',full=True,first=chunk.first));break
            output(dict(error=str(exc),first=chunk.first))
            continue
        except Exception as exc:
            output(dict(error=str(exc),first=chunk.first))
            continue
        output(dict(**tags,estimate=estimates[chunk.first],first=chunk.first,frames=chunk.frames,key=chunk.key,path=str(path),
                    fps=graph['fps'],deps=chunk.deps,editor_ids=editor_ids(chunk),stamps=file_stamps(chunk.program)))



    # One seekable FFmpeg input for each continuous green run. Files stay in place,
    # and the existing follower keeps decoding across internal chunk boundaries.
    from hashlib import sha256
    from ..storage.storage_service import StorageService, touch_cache
    groups = []
    for c in sorted(ready.values(),key=lambda c:c.first):
        if (not groups or groups[-1][-1].first+groups[-1][-1].frames != c.first
                or formats_by_frame.get(c.first) != formats_by_frame.get(groups[-1][-1].first)):
            groups.append([])
        groups[-1].append(c)
    for group in groups:
        if len(group)<2 or stop():
            continue
        fps = Fraction(str(graph['fps']))
        suffix='.mkv' if codec==EXACT else '.preview.mkv'
        body = 'ffconcat version 1.0\n'+''.join(
            f'file {c.key[:2]}/{c.key}{suffix}\nduration {float(c.frames/fps):.12f}\n' for c in group)
        key = sha256(body.encode('ascii')).hexdigest()
        path = root/(key+('.ffconcat' if codec==EXACT else '.preview.ffconcat'))
        try:
            current = path.stat().st_size == len(body) and path.read_bytes() == body.encode('ascii')
        except OSError:
            current = False
        if lookup and not current:
            continue
        if current and not lookup:
            touch_cache(path)
        if not current:
            temp = root/(uuid.uuid4().hex+'.partial')
            try:
                temp.write_bytes(body.encode('ascii'))
                staged = temp.stat()
                store = StorageService()
                with admit(staged.st_size, (temp,), (path,)):
                    check_output(store, path, 'studio_render_run')
                    os.replace(temp, path)
                _register_output(store, path, staged, 'studio_render_run')
            except CacheFull as exc:
                output(dict(error=str(exc),full=True,first=group[0].first))
                continue
            finally:
                temp.unlink(missing_ok=True)
        output(dict(**formats_by_frame.get(group[0].first, tags),run=True,path=str(path),first=group[0].first,key=key,
                    end=group[-1].first+group[-1].frames,starts=[c.first for c in group]))


def main(args=None):
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication(['render-cache'])
    request, results, stop = map(Path,(args or sys.argv[1:]))
    with results.open('w',encoding='utf8') as out:
        def output(row):
            print(json.dumps(row,ensure_ascii=True),file=out,flush=True)
        try:
            run(json.loads(request.read_bytes()),output,stop.exists,yield_after_block=stop.with_name("yield").exists)
        except Exception as error:
            output(dict(error=str(error)))
            return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
