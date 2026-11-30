"""Build workbench-size premultiplied images with the same Qt scaler used on a cache miss."""
import json
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from PySide6.QtCore import qVersion
from PySide6.QtGui import QImage

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from twobyteasr.design.mascot_atlas_file import BANK, HEIGHTS, RATIOS, layer_names, scale_layer, source_digest


def build(folder):
    import hashlib
    rig=json.loads((folder/'rig.json').read_bytes())
    names=layer_names(rig)
    bounds=json.loads((folder/'alpha-bounds.json').read_bytes())['images']
    sources={}
    for name in names:
        data=(folder/name).read_bytes()
        image=QImage.fromData(data)
        if image.isNull():
            raise ValueError(f'Unreadable mascot layer {name}')
        entry=bounds.get(name)
        box=entry['box'] if entry and entry['sha256']==hashlib.sha256(data).hexdigest() else None
        sources[name]=image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied),box
    manifest=dict(version=1,qt=qVersion(),byte_order=sys.byteorder,source_sha256=source_digest(folder,names),sizes={})
    path=folder/BANK
    temporary=path.with_suffix('.partial')
    try:
        with ZipFile(temporary,'w') as bank:
            for height in HEIGHTS:
                for ratio in RATIOS:
                    key=f'{height}@{ratio:g}'
                    rows=manifest['sizes'][key]={}
                    payload=bytearray()
                    for name,(source,box) in sources.items():
                        image,left,top=scale_layer(source,box,height/rig['trim'][3]*ratio)
                        rows[name]=[image.width(),image.height(),left,top]
                        payload.extend(bytes(image.constBits()))
                    bank.writestr(ZipInfo(key+'.bgra'),payload,compress_type=ZIP_DEFLATED)
            bank.writestr(ZipInfo('manifest.json'),json.dumps(manifest,sort_keys=True),compress_type=ZIP_DEFLATED)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


if __name__=='__main__':
    build(root/'assets/mascot/bunny')
