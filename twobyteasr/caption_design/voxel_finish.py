"""Indexed hard-edge reliefs. Each local sprite owns a five-ink palette.

Only draws captions saved while the fixed voxel medium existed (until 2026-12-31), so that they keep looking as they did.
New captions never come here: see open_design and open_scene.
"""


def _path(fill, contour):
    return f'<path fill="{fill}" d="{contour}"/>'


def _tile(variant):
    # Orthographic isometry. A horizontal half-span is sqrt(3)/2
    # times the projected edge. Round once, at the grid boundary.
    ink, grass, moss, earth, soil = '#182427','#78D537','#408628','#AB7548','#714531'
    base = _path(ink,'M0 -116L100 -58L100 58L0 116L-100 58L-100 -58Z')
    base += _path(soil,'M0 4L93 -50V54L0 108L-93 54V-50Z')
    base += _path(earth,'M-93 -50L-4 2V105L-93 54Z')
    # Terrace motifs in face-local coordinates follow each face's axes.
    seams = ''
    for sign in (-1,1):
        def project(u,v):
            return f'{sign*(4+u)} {2+v-round(u*52/89)}'
        def patch(x,y,w,h):
            return 'M'+'L'.join(project(u,v) for u,v in
                    [(x,y),(x+w,y),(x+w,y+h),(x,y+h)])+'Z'
        ledge = patch(0,0,89,24)
        for x,y in ((0,8),(22,15),(33,8),(66,8)):
            ledge += patch(x,24,11,y)
        seams += _path(moss,ledge)
        if sign < 0:
            seams += _path(grass,patch(0,0,89,10)+patch(11,10,22,6)+patch(55,10,11,8))
        texture = [(8,52,17,9),(52,43,24,10),(36,71,12,9),(14,84,22,7),(66,81,13,11)]
        seams += _path(earth if sign>0 else soil,''.join(
            patch(x,y,w,h) for i,(x,y,w,h) in enumerate(texture) if (i+variant+sign)%4))
    top = _path(grass,'M0 -108L89 -56L0 -5L-89 -56Z')
    top += _path(moss,'M-64 -56L-46 -67L-35 -61L-53 -50ZM28 -51L49 -63L61 -56L40 -44ZM-15 -80L-2 -88L10 -81L-3 -73Z')
    return base,seams,top


def _tool(variant):
    # The head and the two-tone shaft share one square lattice.
    palette = dict(x='#10232D',t='#07979A',a='#53F8E4',s='#8A562D',b='#E5AC55')
    grid = [
        '...xxxxxx........',
        '..xtaaaattxx.....',
        '...xxxxxaattx....',
        '........xxaaxx...',
        '.........xxatx...',
        '.........xbxatx..',
        '........xbsxatx..',
        '.......xbsxxxtx..',
        '......xbsx..xax..',
        '.....xbsx...xax..',
        '....xbsx....xax..',
        '...xbsx.....xtx..',
        '..xbsx......xtx..',
        '.xbsx........x...',
        '..xx.............',
    ]
    if variant%2:
        grid[1]='..xtaaaaatxx.....'
    unit=13
    return ''.join(_path(color,''.join(
        f'M{(x-8)*unit} {(y-7)*unit}h{unit}v{unit}h-{unit}Z'
        for y,line in enumerate(grid) for x,c in enumerate(line) if c==code))
        for code,color in palette.items())


def _small(variant):
    body,seams,top=_tile((variant+1)%4)
    return f'<g transform="scale(.7)">{body}{seams}{top}</g>'


def svg(row,style):
    variant=int(row.get('variant',0))
    side=-1 if row.get('side')==-1 else 1
    if row.get('arrangement')=='diagonal':
        side=-side
    if row.get('kind')=='pick':
        side=-side
    wide=row.get('composition')=='quarry'
    dx=(463 if wide else 452)*side
    plain=row.get('composition')=='stack'  # A work without a pickaxe gets a second block instead.
    z=round(.96*min(1.18,max(.82,float(row.get('width',1)))),3)
    span=round(208*min(1.25,max(.8,float(row.get('spread',1)))))
    body,seams,top=_tile(variant)
    rail=_path('#1B282D',f'M-{span} 114h{span*2}v19h-{span*2}Z')
    rail+=_path('#87DA39',''.join(f'M{x} 119h{span//5-4}v8h-{span//5-4}Z'
                                  for x in range(-span+4,span-8,span//5)))
    # Solid contact dust, in small independent clusters on the ground plane.
    motes=''
    for i,(x,y) in enumerate([(-dx,108),(-140,94),(136,94),(dx,80)]):
        chips=''.join(_path(color, f'M{j*16} {j%2*7}h10v10h-10Z')
                      for j,color in enumerate(('#785132','#D3A466','#4C9626')))
        motes+=f'<g transform="translate({x-20} {y})"><g class="ax-chip{i}">{chips}</g></g>'
    return ('<svg class="ax-print" viewBox="-600 -240 1200 480">'
            f'<g class="ax-wing">{rail}</g>'
            f'<g transform="translate({-dx} {0 if wide else 12}) scale({z})"><g class="ax-actor">'
            f'<g class="ax-main">{body}</g><g class="ax-accent">{seams}</g>'
            f'<g class="ax-detail">{top}</g></g></g>'
            f'<g transform="translate({dx} {-55 if wide else -12}) scale({-side} 1)">'
            f'<g class="ax-companion">{_small(variant) if plain else _tool(variant)}</g></g>'
            f'<g class="ax-glow">{motes}</g></svg>')
