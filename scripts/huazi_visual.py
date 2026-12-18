"""C: source renderer with lock-matched local dependencies and only original fixture frames."""
import faulthandler
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import time
from PIL import Image, ImageDraw, ImageFont
from huazi_eval import ROOT, OUT, setup, ledger, dump


def runtime():
    import _winapi
    from twobyteasr.rendering import renderer_environment as env
    source = ROOT/'renderer'
    deps = ROOT.parents[1]/'dist/2ByteASR/renderer'
    assert (source/'package-lock.json').read_bytes()==(deps/'package-lock.json').read_bytes()
    cache = env._cache_dir(source)
    cache.mkdir(parents=True,exist_ok=True)
    target = cache/'dependencies'
    target.mkdir(exist_ok=True)
    if not (target/'node_modules').exists():
        _winapi.CreateJunction(str(deps/'node_modules'),str(target/'node_modules'))
    print('source view',env.renderer_root())


def main(mode, label):
    if mode=='C':
        print('estimate 16 batches of <=12k input, 4096 output: USD 0.137')
        client = setup(label)
    else:
        client = None
        os.environ['2BYTEASR_USER_DATA_ROOT'] = str(OUT.parent/'isolated')
    from huazi_check import project
    from twobyteasr.caption_design.huazi_preview import render, intersects
    runtime()
    if mode=='probe':
        from twobyteasr.caption_design import huazi_preview
        check = huazi_preview.check_letters
        def inspect(diag,text,w,h):
            print(text,diag['fonts_ready'],diag['script_errors'],diag['cue_text'],
                  ''.join(r['text'] for r in diag['semantic_text_runs']),diag.get('missing_caption_glyphs'))
            return check(diag,text,w,h)
        huazi_preview.check_letters = inspect
    from twobyteasr.rendering.renderer_service import GLOBAL_RENDERER_SERVICE
    from huazi_fixtures import rows
    source = rows('live')
    folder = OUT/label
    folder.mkdir(exist_ok=True)
    try:
        for kind in ('live','bright','dark','busy','portrait','hud'):
            dims = (720,1280) if kind=='portrait' else (1280,720)
            p = project('live', OUT.parent/'footage'/('live.mp4' if kind=='hud' else kind+'.mp4'), *dims)
            plan = json.loads((OUT/'select3-live.json').read_text('utf8'))['plan']
            if kind!='live' or mode=='probe':
                plan['items'] = plan['items'][:3]
            if kind=='hud':
                plan['looks']=['hud-lock']
                plan['items']=[dict(plan['items'][0],look='hud-lock',position='bottom')]
            started = time.monotonic()
            final, pictures = render(p,plan,client,print,lambda:False,vision=bool(client and kind!='hud'),sample=True)
            print(kind,len(pictures),time.monotonic()-started)
            (folder/f'{kind}.json').write_text(dump(dict(plan=final,checks=pictures.checks,reviews=pictures.reviews)),'utf8')
            for n,png in pictures.items():
                for suffix,data in [('before',pictures.before[n]),('after',png),*pictures.motion[n].items()]:
                    (folder/f'{kind}-{n}-{suffix}.png').write_bytes(data)
                if kind=='hud':
                    boxes = [(x,y,x+w,y+h) for x,y,w,h in [row['rect'] for row in pictures.checks[n]['roots']]]
                    assert not intersects(*boxes)
            if mode=='probe':
                break
    finally:
        GLOBAL_RENDERER_SERVICE.shutdown()
        print('requests and USD',len(ledger()),sum(r['usd'] for r in ledger()))


if __name__=='__main__':
    faulthandler.dump_traceback_later(540,exit=True)
    main(*sys.argv[1:])

