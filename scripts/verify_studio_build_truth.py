"""Compare a new onedir build with its source fingerprint and compiled code."""
import argparse
import hashlib
import json
import marshal
from pathlib import Path
import sys
import types


def normalized(code):
    return code.replace(co_filename='<source>', co_consts=tuple(
        normalized(item) if isinstance(item, types.CodeType) else item
        for item in code.co_consts))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('exe',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(root))
    from scripts.frozen_payload import build_only
    from twobyteasr.diagnostics.build_identity import source_snapshot_files,source_snapshot_sha256
    from PyInstaller.archive.readers import CArchiveReader
    exe=args.exe.resolve();bundle=exe.parent
    archive=CArchiveReader(str(exe))
    pyz=archive.open_embedded_archive(next(name for name in archive.toc if name.endswith('.pyz')))
    metadata=json.loads((bundle/'2byteasr_build.json').read_text(encoding='utf8'))
    files=source_snapshot_files(root)
    digest,count=source_snapshot_sha256(root,files)
    result={'exe':str(exe),'bytes':exe.stat().st_size,'sha256':hashlib.sha256(exe.read_bytes()).hexdigest(),
        'metadata':metadata,'current_source_sha256':digest,'source_file_count':count,
        'raw':[],'compiled':[],'build_inputs':[],'errors':[]}
    if digest!=metadata['source_sha256'] or count!=metadata['source_file_count']:
        result['errors'].append('source fingerprint mismatch')
    crate = root / 'native/tubai_core'
    native_inputs = {'native/tubai_core/' + name for name in ('Cargo.toml', 'Cargo.lock', 'src/lib.rs')}
    if any(f.relative_to(root).as_posix() in native_inputs for f in files):
        from twobyteasr.projects.native_journal import source_fingerprint, ABI, VERSION
        library = bundle / 'native/tubai_core.dll'
        manifest = json.loads(library.with_suffix('.json').read_bytes())
        result['native_core'] = manifest
        if (manifest.get('source_sha256') != source_fingerprint(crate)
                or manifest.get('sha256') != hashlib.sha256(library.read_bytes()).hexdigest()
                or manifest.get('abi') != ABI or manifest.get('version') != VERSION
                or manifest.get('profile') != 'release' or manifest.get('arch') != 'x86_64-pc-windows-msvc'):
            result['errors'].append('native source, binary, ABI or release mismatch')
    if metadata.get('build_channel') == 'studio-portable-rc1':
        hook = root / 'scripts/rc1_runtime_hook.py'
        if ('rc1_runtime_hook' not in archive.toc or
                normalized(marshal.loads(archive.extract('rc1_runtime_hook'))) !=
                normalized(compile(hook.read_bytes(),str(hook),'exec',optimize=1))):
            result['errors'].append('embedded RC1 profile hook missing or different')
    if metadata.get('studio_core'):
        # 2.0: the hook that starts the native core, and every file it checks before it does.
        hook = root / 'packaging/rust_hook.py'
        if ('rust_hook' not in archive.toc or normalized(marshal.loads(archive.extract('rust_hook'))) !=
                normalized(compile(hook.read_bytes(),str(hook),'exec',optimize=1))):
            result['errors'].append('embedded Studio hook missing or different')
        for name, expected in metadata['studio_core'].items():
            packed = bundle / name
            if not packed.is_file() or hashlib.sha256(packed.read_bytes()).hexdigest() != expected:
                result['errors'].append(f'Studio core mismatch: {name}')
    for source in files:
        relative=source.relative_to(root)
        # Wheel metadata is intentionally installed beside the wheel payload.
        packed=bundle/('wheels/model_wheels.json' if relative.as_posix()=='packaging/model_wheels.json' else relative)
        if packed.is_file():
            if source.read_bytes()!=packed.read_bytes():result['errors'].append(f'raw mismatch: {relative}')
            result['raw'].append(relative.as_posix())
        elif (build_only(relative.as_posix()) or relative.as_posix() in native_inputs
              or source.suffix in {'.spec', '.iss', '.cs'} or relative.as_posix() in {
                'packaging/version_info.txt',
                '.github/workflows/macos-experimental.yml'}
                # packaging/listen_trial: templates scripts/build_listen_trial.py copies into a trial folder.
                or relative.as_posix().startswith(('packaging/macos/', 'packaging/docker/', 'packaging/listen_trial/'))):
            result['build_inputs'].append({'path':relative.as_posix(),'sha256':hashlib.sha256(source.read_bytes()).hexdigest()})
        elif source.suffix!='.py':
            result['errors'].append(f'missing source input: {relative}')
        if source.suffix=='.py' and not relative.as_posix().startswith('packaging/docker/'):
            module='.'.join(relative.with_suffix('').parts)
            if module.endswith('.__init__'):module=module[:-9]
            code=None
            if module in pyz.toc:code=pyz.extract(module)
            elif module in archive.toc:code=marshal.loads(archive.extract(module))
            if code is not None:
                expected=compile(source.read_bytes(),str(source),'exec',optimize=1)
                if normalized(code)!=normalized(expected):result['errors'].append(f'compiled mismatch: {module}')
                result['compiled'].append(module)
            elif not packed.is_file() and not build_only(relative.as_posix()):
                result['errors'].append(f'missing compiled module: {module}')
    # Assets are outside the historical fingerprint; protect the theme touched
    # in the preceding delivery with explicit byte comparisons as well.
    result['theme_assets']=[]
    for source in (root/'assets').rglob('*'):
        if source.is_file() and 'balatro' in str(source).lower():
            relative=source.relative_to(root)
            if not (bundle/relative).is_file() or source.read_bytes()!=(bundle/relative).read_bytes():
                result['errors'].append(f'theme mismatch: {relative}')
            result['theme_assets'].append(relative.as_posix())
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({key:(len(value) if isinstance(value,list) and key!='errors' else value)
        for key,value in result.items() if key!='metadata'},ensure_ascii=False,indent=2))
    return bool(result['errors'])


if __name__=='__main__':
    raise SystemExit(main())
