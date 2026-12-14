"""Split just one stored texture, keeping the surrounding rig and its channel IDs."""
from __future__ import annotations

from hashlib import sha256

import numpy as np

from ..i18n import tr
from . import document as documents, layers


def image(document, layer_id):
    from . import store
    part = next(part for part in document['parts'] if part['id'] == layer_id)
    item = next(item for item in document['textures'] if item['id'] == part['texture'])
    return layers.pixels(store.texture_path(item['sha256']).read_bytes())


def islands(rgba, name):
    """Each connected island; tiny flecks stay with the largest piece. Bound the number of new textures."""
    import cv2
    count, labels, stats, _ = cv2.connectedComponentsWithStats((rgba[..., 3] > 0).astype(np.uint8))
    order = sorted(range(1, count), key=lambda n: -stats[n, cv2.CC_STAT_AREA])
    kept = [n for n in order if stats[n, cv2.CC_STAT_AREA] >= 4][:32]
    if len(kept) < 2:
        raise layers.CannotImport(tr('没有找到分开的区域，请用点选、框选或套索拆层'))
    if len(order) != len(kept):
        lut = np.full(count, kept[0], dtype=np.int32)
        lut[0], lut[kept] = 0, kept
        labels = lut[labels]
    for index, n in enumerate(kept):
        x, y, w, h = cv2.boundingRect((labels == n).astype(np.uint8))
        crop = rgba[y:y+h, x:x+w].copy()
        crop[labels[y:y+h, x:x+w] != n] = 0
        yield layers.Layer(f'{name} {index+1}', crop, x, y)


def _free(items, stem):
    taken = {item['id'] for item in items}
    return next(f'{stem}{i}' for i in range(len(items)+1) if f'{stem}{i}' not in taken)


def controls(document, layer_id):
    """The only pin and chain identities invalidated by splitting the selected texture."""
    meshes = {m['id'] for m in document['meshes'] if m['part'] == layer_id}
    pins = {p['id'] for p in document['pins'] if p['mesh'] in meshes}
    chains = {c['id'] for c in document['chains'] if c['kind'] == 'pins' and pins.intersection(c['nodes'])}
    return pins, chains


def _remaining(values, pins, chains):
    removed = {f'pin:{pin}' for pin in pins} | {f'chain:{chain}' for chain in chains}
    return {key: value for key, value in values.items() if key.rpartition('.')[0] not in removed}


def detached(record, document, layer_id):
    """Drop only the tracks owned by controls of this layer, including baked samples and act overrides."""
    pins, chains = controls(document, layer_id)
    if not pins:
        return record
    out = dict(record)
    if out.get('keys'):
        out['keys'] = _remaining(record['keys'], pins, chains)
    if out.get('baked'):
        out['baked'] = [cid for cid in out['baked'] if cid not in chains]
    if out.get('acts'):
        acts = []
        for act in out['acts']:
            if not isinstance(act, dict) or not isinstance(act.get('values'), dict):
                acts.append(act)
                continue
            values = _remaining(act['values'], pins, chains)
            if values or act.get('expression'):
                acts.append(dict(act, values=values))
        out['acts'] = acts
    for field in ('keys', 'baked', 'acts'):
        if not out.get(field):
            out.pop(field, None)
    return out


def _unpin(document, layer_id):
    pins, chains = controls(document, layer_id)
    if not pins:
        return document

    def freed(item):
        return {k: v for k, v in item.items() if k not in ('follow', 'follow_by')} if item.get('follow') in pins else item

    out = dict(document, pins=[freed(p) for p in document['pins'] if p['id'] not in pins],
               chains=[freed(c) for c in document['chains'] if c['id'] not in chains])
    if out.get('animations'):
        out['animations'] = [dict(a, tracks=_remaining(a['tracks'], pins, chains)) for a in out['animations']]
    return out


def refusal(document, layer_id, record=None):
    """Protect warp animation and clip-specific opacity tracks. Pin removal is explained before splitting."""
    source = next((p for p in document['parts'] if p['id'] == layer_id), None)
    if source is None:
        return tr('这个部位已经不在了')
    meshes = {m['id'] for m in document['meshes'] if m['part'] == layer_id}
    channel = f'part:{layer_id}.opacity'
    if (source.get('warp')
            or any(s['mesh'] in meshes for s in document.get('shapes') or ())
            or any(channel in (a.get('tracks') or {}) for a in document.get('animations') or ())
            or channel in ((record or {}).get('keys') or {})):
        return tr('这一层有网格变形或透明度动画，拆分会改变动作，请先解除这些绑定')
    return ''


def divided(document, layer_id, rgba, pieces, *, stopped=lambda: False):
    """Keep one piece on the old part. Siblings inherit its bone and separate copies of its grid geometry.
    Grids need the original UV space; unmeshed textures can be cropped to their actual bounds.
    """
    why = refusal(document, layer_id)
    if why:
        raise layers.CannotImport(why)
    document = _unpin(document, layer_id)
    source = next(item for item in document['parts'] if item['id'] == layer_id)
    mesh = next((m for m in document['meshes'] if m['part'] == layer_id), None)
    textures = layers.stored_textures(document)
    out = dict(document, textures=list(document['textures']), meshes=list(document['meshes']), parts=[])
    forms = [item for item in document.get('keyforms') or () if item.get('target') == f'part:{layer_id}']
    if forms:
        out['keyforms'] = list(document['keyforms'])
    if not any(p is not source and p['texture'] == source['texture'] for p in document['parts']):
        textures.pop(source['texture'])
        out['textures'] = [item for item in out['textures'] if item['id'] != source['texture']]
    left, top, width, height = source['rect']
    sx, sy = width/rgba.shape[1], height/rgba.shape[0]
    others = sorted(document['parts'], key=lambda p: p['order'])
    # IDs of parts yet to be placed are reserved too.
    reserved = list(document['parts'])
    total = 0
    for item in others:
        if item is not source:
            out['parts'].append(dict(item, order=len(out['parts'])))
            continue
        for index, piece in enumerate(pieces):
            if stopped():
                raise InterruptedError
            pixels = piece.rgba
            h, w = pixels.shape[:2]
            rect = [left+sx*piece.x, top+sy*piece.y, sx*w, sy*h]
            if mesh or forms:
                rect = source['rect']
                full = np.zeros_like(rgba)
                full[piece.y:piece.y+h, piece.x:piece.x+w] = pixels
                pixels = full
            total += pixels.shape[0]*pixels.shape[1]
            if total > 64_000_000:
                raise layers.CannotImport(tr('拆出的图层太大，请减少拆分数量'))
            blob, (w, h) = layers._png(pixels)
            digest = sha256(blob).hexdigest()
            tid = _free(out['textures'], 'split_t')
            textures[tid] = blob
            out['textures'].append(dict(id=tid, sha256=digest, file=f'textures/{digest}.png', width=w, height=h))
            pid = _free(reserved, 'split_p') if index else layer_id
            part = dict(source, id=pid, name=piece.name, texture=tid, rect=rect, order=len(out['parts']))
            if piece.tag:
                part['tags'] = [piece.tag, *(tag for tag in source['tags'] if tag.startswith('group:'))]
            if index and forms:
                out['keyforms'].extend(dict(form, target=f'part:{pid}') for form in forms)
            if mesh and index:
                out['meshes'].append(dict(mesh, id=_free(out['meshes'], 'split_m'), part=pid))
            reserved.append(part)
            out['parts'].append(part)
    if len(out['parts']) <= len(others):
        raise layers.CannotImport(tr('没有找到分开的区域，请用点选、框选或套索拆层'))
    return layers.Imported(documents.validate(out), textures, document['name'], list(getattr(pieces, 'notes', ())))
