"""Versioned, packaged art skills consumed by both normal authoring routes."""
import hashlib
from pathlib import Path
from functools import lru_cache

VERSION = 'theme-identity-20261216.2'


@lru_cache(maxsize=16)
def _document(path,mtime,size):
    return Path(path).read_bytes()


def load_design_guidance(raw_prompt, *, root=None):
    if root is None:
        from ..runtime_paths import detect_install_root
        root = detect_install_root()
    directory = Path(root) / 'assets/design-skills'
    # The craft of effect letters goes with every request (2026-12-15), the subject files by name.
    names = ['abstract-caption.md', 'effect-lettering.md']
    text = str(raw_prompt).casefold()
    from .material_intent import requested
    if requested(text):
        names.append('material-caption.md')
    theme = 'user-defined'
    from .caption_style_reference import is_balatro
    from .caption_noita import is_noita
    if is_noita(raw_prompt):
        theme = 'Noita'
        names.append('noita-caption.md')
    elif is_balatro(raw_prompt):
        theme = 'Balatro'
        names.append('balatro-caption.md')
    elif any(word in text for word in ('塞尔达', '赛尔达', '薩爾達', 'zelda')):
        theme = 'Zelda'
        names.append('zelda-caption.md')
    elif any(word in text for word in ('初音', 'miku', 'hatsune')):
        theme = 'Miku'
        names.append('references/miku.md')
    elif any(word in text for word in ('minecraft', '我的世界', '麦块', '當個創世神', '当个创世神')):
        theme = 'Minecraft'
        names.append('pixel-sandbox-caption.md')
        names.append('references/minecraft.md')
    elif any(word in text for word in ('泰拉瑞亚', '泰拉瑞亞', 'terraria', '星露谷', 'stardew', '像素', 'pixel', '8bit', '8-bit')):
        theme = 'Pixel sandbox'
        names.append('pixel-sandbox-caption.md')
    contents, receipts = [], []
    for name in names:
        path=directory/name;stat=path.stat()
        data = _document(str(path),stat.st_mtime_ns,stat.st_size)
        document=data.decode('utf8')
        # Skill routing belongs to the host, not to the completion model.
        if document.startswith('---\n'):document=document.split('---\n',2)[-1]
        document=document.split('# 产品调用路径',1)[0].strip()
        contents.append(document)
        receipts.append({'path':'assets/design-skills/'+name,
                         'sha256':hashlib.sha256(data).hexdigest(), 'bytes':len(data)})
    return '\n\n'.join(contents), {'version':VERSION, 'theme':theme, 'files':receipts}
