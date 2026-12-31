"""Build a disposable, opt-in Rust worker. Never edit a source checkout."""
from pathlib import Path
import os
import shutil
import subprocess
import sys


def replace(path, before, after):
    body = path.read_text('utf8')
    if body.count(before) != 1:
        raise RuntimeError(f'unsupported source: {path.name} anchor {before!r}')
    path.write_text(body.replace(before, after), 'utf8')


def build(tree, dest):
    if 'BUILD' not in os.getenv('DEVQ_HELD', '').split(','):
        raise RuntimeError('run with devq build --writes <dest>')
    dest.mkdir(parents=True, exist_ok=False)
    for name in ('rust-document', 'rust-subtitles'):
        shutil.copytree(tree/name, dest/name, ignore=shutil.ignore_patterns('target', '.git'))
    table = Path('twobyteasr/projects/project_fields.json')
    (dest/table).parent.mkdir(parents=True)
    shutil.copyfile(tree/table, dest/table)
    src = dest/'rust-document/src'
    shutil.copyfile(Path(__file__).with_name('clock.rs'), src/'lab.rs')
    replace(src/'main.rs', 'mod allocation;', 'mod allocation;\nmod lab;')
    replace(src/'main.rs', 'let result = request', '''
        lab::start(request.as_ref().ok().and_then(|q| q["_lab"].as_u64()));
        let result = request''')
    replace(src/'main.rs', 'Ok(v) => json!', '''Ok(mut v) => {
                lab::finish(&mut v);
                json!''')
    replace(src/'main.rs', '"result":v}),', '"result":v}) },')
    replace(src/'session.rs', 'let start = std::time::Instant::now();\n                    let (mut result, update)',
            'let core_start = crate::lab::now();\n                    let start = std::time::Instant::now();\n                    let (mut result, update)')
    replace(src/'session.rs', 'result["core_us"] =', 'crate::lab::mark("core", core_start);\n                    result["core_us"] =')
    replace(src/'beside.rs', 'queue.lock().ok()', '''{
        let before = crate::lab::now();
        let guard = queue.lock().ok();
        crate::lab::mark("lock", before);
        guard
    }''')
    subprocess.run(['cargo', 'build', '--offline', '--locked', '--release', '-j', '2',
                    '--target-dir', str(dest/'target')], cwd=src.parent, check=True, timeout=480)


if __name__ == '__main__':
    if len(sys.argv)!=3:
        raise SystemExit("usage: worker.py TREE NEW_BUILD_DIRECTORY")
    build(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]).resolve())
