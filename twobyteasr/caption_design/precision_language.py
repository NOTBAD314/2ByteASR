"""Public, bounded artwork vocabulary. No subject lookup or theme templates."""
from .precision_vector import vector_layers


def art_skill():
    from ..runtime_paths import detect_install_root
    from .design_guidance import _document
    path = detect_install_root() / 'assets/design-skills/motion-art-direction/SKILL.md'
    stat = path.stat()
    data = _document(str(path), stat.st_mtime_ns, stat.st_size)
    return data.decode('utf8').replace('\r\n','\n').split('---\n',2)[-1].strip()


def _bounds(row):
    """Bounds of visible samples before translation, rotation and clipping."""
    import re
    kind = row['kind']
    from . import drawing_tools
    if kind in drawing_tools.KINDS:
        return drawing_tools.bounds(row)
    if kind == 'matrix':
        bits = row['bits']
        pitch = row.get('pitch',12)
        points = [((x-(len(line)-1)/2)*pitch, (y-(len(bits)-1)/2)*pitch)
                  for y,line in enumerate(bits) for x,c in enumerate(line) if c=='1']
        pad = pitch*.35
    elif kind=='path':
        parts = re.findall(r'[A-Za-z]|[+-]?(?:\d+\.?\d*|\.\d+)',row['d'])
        sizes = dict(M=2,L=2,H=1,V=1,Q=4,T=2,C=6,S=4,A=7,Z=0)
        # free_path already checked commands and arities. Control points
        # bound Bezier curves, while arc flags and radii are not coordinates.
        points=[]
        i=0
        x=y=0
        while i < len(parts):
            if parts[i].isalpha():
                op=parts[i]
                i+=1
            cmd=op.upper()
            size=sizes[cmd]
            if not size:
                continue
            args=[float(t) for t in parts[i:i+size]]
            i+=size
            if cmd=='H':
                x=args[0]+(x if op.islower() else 0)
                points.append((x,y))
            elif cmd=='V':
                y=args[0]+(y if op.islower() else 0)
                points.append((x,y))
            else:
                if cmd=='A':
                    args=args[-2:]
                points.extend((u+(x if op.islower() else 0),v+(y if op.islower() else 0))
                              for u,v in zip(args[::2],args[1::2]))
                x,y=points[-1]
        pad=0
    else:
        r = row.get('r',120)
        return -r,-r,r,r
    xx,yy=zip(*points)
    return min(xx)-pad,min(yy)-pad,max(xx)+pad,max(yy)+pad


def validate_layers(rows):
    """Require a legible structural extent; copies and tiny marks add no votes."""
    _, features=vector_layers(rows,{k:'#ffffff' for k in ('light','metal','deep','energy','accent')})
    for row in rows:
        kind=row['kind']
        if row.get('opacity',1)<.16 or kind in ('ticks','dial','arc'):
            continue
        if 'rows' not in row and 'map' not in row and row.get('ink','light')=='none' and (row.get('fill','none')=='none'
                or kind in ('filigree','branch','matrix','compound')):
            continue
        if kind=='matrix' and sum(line.count('1') for line in row['bits'])<3:
            continue
        if kind=='flare' and row.get('n',1)<3:
            continue
        left,top,right,bottom=_bounds(row)
        if 'clip' in row:
            x,y,r,b=_bounds(dict(kind='path',d=row['clip']))
            left,top,right,bottom=max(x,left),max(y,top),min(r,right),min(b,bottom)
        width,height=right-left,bottom-top
        if max(width,height)>=40 and min(width,height)>=2:
            return features
    raise ValueError('未见可辨的主体轮廓，请保留可见的主形并为它留出空间。')
