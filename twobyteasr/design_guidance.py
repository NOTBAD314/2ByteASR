"""Versioned, packaged art skills consumed by both normal authoring routes."""
import hashlib
from pathlib import Path

VERSION = 'framed-theme-workflow-20260921.2'


def load_design_guidance(raw_prompt, *, root=None):
    if root is None:
        from .runtime_paths import detect_install_root
        root = detect_install_root()
    directory = Path(root) / 'assets/design-skills'
    names = ['2byteskill/SKILL.md', 'subtitle-theme-aesthetics/SKILL.md']
    text = str(raw_prompt).casefold()
    theme = 'user-defined'
    if any(word in text for word in ('初音', 'miku', 'hatsune')):
        theme = 'Miku'; names.append('references/miku.md')
    elif any(word in text for word in ('minecraft', '我的世界')):
        theme = 'Minecraft'; names.append('references/minecraft.md')
    contents, receipts = [], []
    for name in names:
        data = (directory / name).read_bytes()
        document=data.decode('utf8')
        # Skill routing belongs to the host, not to the completion model.
        if document.startswith('---\n'):document=document.split('---\n',2)[-1]
        document=document.split('# 产品调用路径',1)[0].strip()
        contents.append(document)
        receipts.append({'path':'assets/design-skills/'+name,
                         'sha256':hashlib.sha256(data).hexdigest(), 'bytes':len(data)})
    return '\n\n'.join(contents), {'version':VERSION, 'theme':theme, 'files':receipts}
