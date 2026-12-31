"""Versioned, packaged art skills consumed by both normal authoring routes."""
import hashlib
from pathlib import Path
from functools import lru_cache
import re

VERSION = 'open-techniques-20261231.1'
# Ways of drawing, never subjects: every request is offered the same list and its author picks.
TECHNIQUES = ('pixel-grid', 'block-volume', 'layered-card', 'painted-ornament', 'stage-rhythm', 'material-surface')


@lru_cache(maxsize=16)
def _document(path,mtime,size):
    return Path(path).read_bytes()


def _guide(directory, name):
    path=directory/name;stat=path.stat()
    data = _document(str(path),stat.st_mtime_ns,stat.st_size)
    document=data.decode('utf8').replace('\r\n','\n')
    heading={}
    if document.startswith('---\n'):
        _,front,document=document.split('---\n',2)
        heading=dict(line.split(': ',1) for line in front.splitlines() if ': ' in line)
    return heading, document.strip(), {'path':'assets/design-skills/'+name,
                                       'sha256':hashlib.sha256(data).hexdigest(), 'bytes':len(data)}


def _directory(root=None):
    if root is None:
        from ..runtime_paths import detect_install_root
        root = detect_install_root()
    return Path(root) / 'assets/design-skills'


def chosen_techniques(direction, *, root=None):
    """The guides a design asks for itself: its author ends it with 「技法：…」."""
    direction = direction or {}
    text = str(direction.get('design') or (direction.get('design_spec') or {}).get('design') or '')
    named = re.findall(r'技法\s*[:：]([^\n]*)', text)
    if not named:
        return ()
    directory = _directory(root)
    return tuple(name for name in TECHNIQUES
                 if name in named[-1] or _guide(directory, f'techniques/{name}.md')[0]['title'] in named[-1])[:2]


def load_design_guidance(raw_prompt, *, techniques=None, root=None):
    """The craft every request gets, then the techniques its design chose, or the short list to choose from.

    ``raw_prompt`` picks nothing: a word in a request says what to show, not how to draw it."""
    directory = _directory(root)
    names = ['abstract-caption.md', 'effect-lettering.md', *(f'techniques/{name}.md' for name in techniques or ())]
    contents, receipts = [], []
    for name in names:
        _,document,receipt = _guide(directory, name)
        contents.append(document);receipts.append(receipt)
    if techniques is None:
        rows = []
        for name in TECHNIQUES:
            heading,_,receipt = _guide(directory, f'techniques/{name}.md')
            rows.append(f"- {heading['title']}：{heading['description']}");receipts.append(receipt)
        contents.append('# 可选技法\n\n什么题材都能用，也可以都不用。技法只管怎么画，画什么、用什么颜色由题目决定。\n'+'\n'.join(rows))
    return '\n\n'.join(contents), {'version':VERSION, 'techniques':list(techniques or ()), 'files':receipts}
