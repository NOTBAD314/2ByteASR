"""Isolated in-process checks of real imported layer overlays and pin removal."""
from __future__ import annotations


def unnamed():
    """An anonymous silhouette with both free-hanging locks on one texture."""
    import numpy as np
    from ..puppet import layers

    def layer(name, color, *boxes):
        rgba = np.zeros((360, 300, 4), np.uint8)
        for left, top, right, bottom in boxes:
            rgba[top:bottom, left:right] = (*color, 255)
        return layers.Layer(name, rgba, 0, 0)
    parts = [layer('Layer 1', (53, 112, 180), (90, 137, 210, 335)),
             layer('Layer 2', (250, 200, 164), (77, 28, 223, 149)),
             layer('Layer 3', (148, 74, 157), (50, 46, 81, 282), (220, 46, 251, 282))]
    return layers.document_from(parts, 'Layer 1..3', (300, 360))


def render(document):
    """Ask the installed core to rebuild meshes, render and return a nontransparent picture."""
    from ..puppet import engine_process, store
    textures = [dict(id=t['id'], path=str(store.texture_path(t['sha256'])), sha256=t['sha256'])
                for t in document['textures']]
    with engine_process.start() as engine:
        engine.call('open', doc='layers', document=document, textures=textures)
        result, pixels = engine.call_frame('render', doc='layers', width=300, height=360, deform='arap', pose={})
    return result['bytes'] == 300 * 360 * 4 and any(pixels[3::4])


def run(page, output, check, wait, shot, seek):
    from ..puppet import layer_split
    from ..studio import puppet_decompose, puppet_import
    card = page.puppet_card
    session, panel = card.session, card.rig_card
    card.open_rig()
    if not check('PSD rig panel', wait(6000, lambda: panel.ready)):
        return
    if '图层' in panel.folded:
        panel.heads['图层'].click()
    if not check('PSD layer list', wait(6000, lambda: bool(panel.layers.images))):
        return
    doc = session.document()
    candidates = [p for p in doc['parts'] if p['visible'] and layer_split.controls(doc, p['id'])[1]
                  and not layer_split.refusal(doc, p['id'], session.record())]
    chosen = next((p for p in candidates if '刘海' in p['name']), candidates[0] if candidates else None)
    if not check('PSD chain layer', chosen is not None):
        return
    panel.layers.picked.emit(chosen['id'])
    card.into_view(panel.layers)
    wait(350)
    shot('layers-psd')
    shot('layers-psd-panel', card.card)
    check('PSD highlight', session.layer == chosen['id'] and chosen['id'] in panel.layers.images,
          [chosen['name'], len(doc['parts'])])
    before, count = session.record(), page.undo_stack.index()
    panel.split.click()
    dialog = getattr(page, puppet_decompose.OPEN, None)
    if not check('PSD lasso dialog', dialog is not None and wait(5000, lambda: dialog.rgba is not None)):
        return
    h, w = dialog.rgba.shape[:2]
    dialog.lasso([(0, 0), (w/2, 0), (w/2, h), (0, h)])
    wait(150)
    shot('layers-psd-lasso', dialog)
    dialog.go.click()
    ok = wait(16000, lambda: page.undo_stack.index() == count+1)
    now = session.document()
    removed = layer_split.controls(doc, chosen['id'])[1]
    remain = {chain['id'] for chain in doc['chains']} - removed
    if not check('PSD split and render', ok and len(now['parts']) == len(doc['parts'])+1
                 and {c['id'] for c in now['chains']} == remain and render(now),
                 [len(now['parts']), len(now['chains'])]):
        return
    wait(300)
    shot('layers-psd-after', card.card)
    page.undo_stack.undo()
    check('PSD split undone', wait(3000, lambda: session.record() == before))
    # Exercise the normal toolbar action on an unrigged, untagged document without requiring any network.
    previous, previous_clip = page._selected_video_clip()
    puppet_import._put(page, puppet_import.filed(unnamed()), 'Layer 1..3')
    wait(250)
    if not check('untagged layers', len(session.document()['parts']) == 3 and not session.document().get('bones')):
        return
    card.rig_button.click()
    ok = wait(10000, lambda: bool(session.document().get('chains')))
    doc = session.document()
    if not check('unnamed automatic rig and sway', ok and bool(doc.get('bones')) and render(doc),
                 [len(doc.get('bones', ())), len(doc['chains'])]):
        return
    card.open_rig()
    wait(350)
    if '图层' in panel.folded:
        panel.heads['图层'].click()
    panel.layers.picked.emit('p2')
    card.into_view(panel.layers)
    wait(300)
    shot('layers-unnamed', card.card)
    for how in ('islands', 'lasso'):
        before = session.record()
        count = page.undo_stack.index()
        panel.layers.picked.emit('p2')
        wait(120)
        panel.split.click()
        dialog = getattr(page, puppet_decompose.OPEN, None)
        if not check('split dialog ' + how, dialog is not None and wait(5000, lambda: dialog.rgba is not None)):
            return
        if how == 'lasso':
            h, w = dialog.rgba.shape[:2]
            dialog.lasso([(0, 0), (w/2, 0), (w/2, h), (0, h)])
        wait(150)
        shot('layers-' + how, dialog)
        (dialog.subject if how == 'islands' else dialog.go).click()
        ok = wait(10000, lambda: page.undo_stack.index() == count+1)
        now = session.document()
        if not check('split ' + how, ok and len(now['parts']) == 4 and not now['chains'] and not now['pins']
                     and now['bones'] == doc['bones'] and render(now), len(now['parts'])):
            return
        wait(200)
        shot('layers-after-' + how, card.card)
        page.undo_stack.undo()
        check('undo ' + how, wait(3000, lambda: session.record() == before))
    page.undo_stack.undo()
    page.undo_stack.undo()
    page._video_clip_selected(previous.id, previous_clip.id)
