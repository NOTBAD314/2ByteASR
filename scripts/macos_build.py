# SPDX-License-Identifier: GPL-3.0-only
"""Build a real arm64 .app on macOS, with immutable input/dependency receipts."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
LOCK=ROOT/"packaging/macos/native-dependencies.lock.json"


def sha256(path: Path) -> str:
    digest=hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda:stream.read(4*1024*1024),b""): digest.update(block)
    return digest.hexdigest()


def is_macho(path: Path) -> bool:
    try:
        with path.open("rb") as stream: header=stream.read(4)
        return header in {bytes.fromhex(x) for x in ("feedface","feedfacf","cefaedfe","cffaedfe","cafebabe","bebafeca","cafebabf","bfbafeca")}
    except OSError: return False


def native_host_problem() -> str:
    if sys.platform!="darwin" or platform.machine()!="arm64": return "Native Apple Silicon macOS is required; Windows cannot cross-build this .app."
    if sys.version_info[:2]!=(3,10): return "Use the locked Python 3.10 runtime."
    from twobyteasr.system.macos_compatibility import compatibility_problem
    problem = compatibility_problem()
    if problem: return problem
    return ""


def input_paths(root: Path) -> list[Path]:
    selected=[]
    trees=("twobyteasr","scripts","packaging","renderer","assets","licenses","lexicons","third_party","docs/design","docs/api-setup","installer","native/twobyte_engine","native/subtitle_search",
           "rust-document","rust-subtitles","rust-render","rust-timeline","rust-proxy")
    for directory in trees:
        parent=root/directory
        if not parent.exists(): continue
        for path in parent.rglob("*"):
            if not path.is_file(): continue
            parts=set(path.relative_to(root).parts)
            if parts & {"node_modules",".git","__pycache__","tmp","logs","reports",".pytest_cache"}: continue
            if directory.startswith(("native", "rust-")) and parts & {"artifacts","target"}: continue
            if path.suffix.casefold() in {".pyc",".pyo",".exe",".dll",".pyd",".whl",".log",".2byteproj",".2byteasr"}: continue
            if path.name.casefold() in {"secrets.json","secrets.dat",".env"}: continue
            selected.append(path)
    for path in root.iterdir():
        if path.is_file() and (path.suffix==".py" or path.name in {
            "2byteasr_version.json","dependencies.lock.json","game_profiles.json","glossary.txt",
            "requirements-main.txt","LICENSE","PROJECT_LICENSE.md","SOURCE_DELIVERY.md",
            "BUILD_FROM_SOURCE.md","THIRD_PARTY_NOTICES.md","CONTRIBUTING.md"}): selected.append(path)
    return sorted(set(selected),key=lambda p:p.relative_to(root).as_posix())


def copy_snapshot(root: Path,destination: Path) -> list[dict]:
    paths=input_paths(root)
    before={p.relative_to(root).as_posix():sha256(p) for p in paths}
    rows=[]
    for path in paths:
        name=path.relative_to(root).as_posix()
        target=destination/name
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(path,target)
        if sha256(target)!=before[name] or sha256(path)!=before[name]: raise RuntimeError("Source changed while snapshotting: "+name)
        rows.append({"path":name,"bytes":target.stat().st_size,"sha256":before[name]})
    if [p.relative_to(root).as_posix() for p in input_paths(root)]!=list(before): raise RuntimeError("Input set changed while snapshotting")
    if any(sha256(path)!=before[path.relative_to(root).as_posix()] for path in paths):
        raise RuntimeError("Source changed before snapshot was sealed")
    return rows


def unpack_verified_node(archive: Path,destination: Path):
    with tarfile.open(archive) as bundle:
        for member in bundle.getmembers():
            target=(destination/member.name).resolve()
            if not target.is_relative_to(destination.resolve()): raise RuntimeError("Unsafe native Node archive member")
            if member.issym() or member.islnk():
                link=(target.parent/member.linkname).resolve() if member.issym() else (destination/member.linkname).resolve()
                if not link.is_relative_to(destination.resolve()): raise RuntimeError("Unsafe native Node archive link")
        bundle.extractall(destination)


def run(command,*,log: Path,cwd=None,env=None,timeout=1800):
    with log.open("ab") as stream:
        result=subprocess.run(list(map(str,command)),cwd=cwd,env=env,stdout=stream,stderr=subprocess.STDOUT,timeout=timeout)
    if result.returncode: raise RuntimeError(f"Command failed ({result.returncode}); see {log}")


def bundle_inventory(app: Path) -> list[dict]:
    """Account for permissions and symlinks, rather than dereferencing the ZIP."""
    rows=[]
    for path in sorted(app.rglob("*")):
        row={"path":path.relative_to(app).as_posix(),"mode":path.lstat().st_mode & 0o777}
        if path.is_symlink():
            row.update(kind="symlink",target=os.readlink(path))
            resolved=path.resolve()
            if not resolved.is_relative_to(app.resolve()):
                raise RuntimeError("Bundle link escapes the app: "+row["path"])
        elif path.is_file(): row.update(kind="file",bytes=path.stat().st_size,sha256=sha256(path))
        else: row.update(kind="directory")
        rows.append(row)
    return rows


def finder_environment(boundary: Path) -> dict:
    # Deliberately omit the build venv, Homebrew, Python overrides and all
    # build-time TWOBYTEASR_MAC_* values. Test isolation is explicit and is
    # unrelated to an ordinary user's persistent Application Support data.
    env={key:os.environ[key] for key in ("HOME","LANG","LC_ALL","TMPDIR","DISPLAY") if key in os.environ}
    env.update(PATH="/usr/bin:/bin:/usr/sbin:/sbin",PYTHONNOUSERSITE="1",
               TWOBYTEASR_TEST_ROOT=str(boundary))
    return env


def selected_media_libraries(ffmpeg: Path) -> list[Path]:
    """Explicit full-build libraries win PyInstaller's first-entry deduplication.

    mpv depends on the standard FFmpeg formula with the same library basenames.
    Analysis sorts explicit inputs, so executable input order is insufficient.
    Seed the selected keg libraries explicitly before dependency discovery.
    """
    keg=ffmpeg.resolve().parent.parent
    libraries=sorted((keg/'lib').glob('*.dylib'))
    if not libraries:raise RuntimeError('Selected FFmpeg keg has no native libraries')
    for path in libraries:
        if not path.resolve().is_relative_to(keg):
            raise RuntimeError('Selected FFmpeg library escapes its keg: '+str(path))
    return libraries


SYSTEM_LIBRARY_PREFIXES=('/usr/lib/','/System/')
LOAD_COMMANDS=('LC_LOAD_DYLIB','LC_LOAD_WEAK_DYLIB','LC_REEXPORT_DYLIB','LC_LOAD_UPWARD_DYLIB')


def load_commands(binary: Path) -> tuple[list[tuple[str,bool]], list[str]]:
    """The libraries one Mach-O loads (name, weak) and its LC_RPATH entries, as dyld reads them."""
    text=subprocess.check_output(['/usr/bin/otool','-l',str(binary)],text=True)
    libraries,rpaths,command=[],[],None
    for line in text.splitlines():
        field=line.strip()
        if field.startswith('cmd '):command=field.split()[1]
        elif command in LOAD_COMMANDS and field.startswith('name '):
            libraries.append((field[5:].rsplit(' (offset',1)[0],command=='LC_LOAD_WEAK_DYLIB'))
        elif command=='LC_RPATH' and field.startswith('path '):
            rpaths.append(field[5:].rsplit(' (offset',1)[0])
    return libraries,rpaths


def resolve_load_name(name: str, binary: Path, executable: Path, rpaths: list[str]) -> Path | None:
    def expand(value: str) -> Path:
        return Path(value.replace('@loader_path',str(binary.parent)).replace('@executable_path',str(executable.parent)))
    if name.startswith('@rpath/'):
        candidates=[expand(rpath)/name[len('@rpath/'):] for rpath in rpaths]
    else:
        candidates=[expand(name)]
    return next((path for path in candidates if path.is_file()),None)


def media_tool_libraries(tools: list[Path], selected: list[Path], replacements: list[Path]) -> list[Path]:
    """Every Homebrew library the bundled ffmpeg, ffprobe and mpv load, for the app's top level.

    2026-12-18 (1.3.2 Mac build): opencv-python-headless, PyAV and Pillow wheels carry their own
    gnutls, zmq, sodium, vpx, freetype ... PyInstaller gives each basename a single top-level
    entry, and the wheel copies had taken names the Homebrew ffmpeg-full links, so the packaged
    ffmpeg died in dyld (SIGABRT) on `-version`. Explicit inputs win that entry, as for the
    selected FFmpeg libraries. The selected libraries and the rebuilt compatibility libraries
    keep their names; the wheels keep using their own copies beside their extensions.
    """
    owner={path.name:path for path in [*replacements,*selected]}
    chosen,visited=[],set()
    queue=[(binary,binary,[]) for binary in [*tools,*selected,*replacements]]
    while queue:
        binary,executable,inherited=queue.pop(0)
        if binary.resolve() in visited:continue
        visited.add(binary.resolve())
        libraries,own=load_commands(binary)
        rpaths=own+inherited
        for name,weak in libraries:
            if name.startswith(SYSTEM_LIBRARY_PREFIXES):continue
            base=Path(name).name
            if base not in owner:
                path=resolve_load_name(name,binary,executable,rpaths)
                if path is None:
                    if weak:continue
                    raise RuntimeError(f'{binary} loads {name}, which is not on this Mac')
                owner[base]=path
                chosen.append(path)
            queue.append((owner[base],executable,rpaths))
    return chosen


def force_top_level(binaries: list, datas: list, libraries: list[Path]) -> tuple[list, list]:
    """Give each library its basename at the app's top level, replacing what Analysis chose there.

    Analysis keeps one entry per destination and ranks a wheel's top-level SYMLINK (to
    cv2/.dylibs/libgnutls.30.dylib) above an explicit BINARY, and every collected binary is
    rewritten to load @rpath/<basename> from the top level. Analysis files those SYMLINK
    entries under `datas` (the first try, which only filtered `binaries`, changed nothing).
    The wheels' own files stay where they are; their extensions then load the (newer,
    same-soname) Homebrew copy.
    """
    names={path.name:path for path in libraries}
    kept=lambda toc:[entry for entry in toc if entry[0] not in names]
    return kept(binaries)+[(name,str(path),'BINARY') for name,path in names.items()],kept(datas)


def verify_packaged_media(app: Path, required_filters: list[str], environment: dict) -> dict:
    from scripts.macos_media_contract import verify_required_filters
    tool=app/'Contents/Frameworks/tools/ffmpeg/bin/ffmpeg'
    def output(*arguments: str) -> str:
        # dyld writes the missing library or symbol to stderr; keep it in the failure.
        done=subprocess.run([str(tool),*arguments],env=environment,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=30)
        if done.returncode:
            raise RuntimeError(f'Packaged ffmpeg {" ".join(arguments)} ended with {done.returncode}:\n{done.stdout[-6000:]}')
        return done.stdout
    version=output('-version')
    filters=output('-hide_banner','-filters')
    verify_required_filters(filters,required_filters)
    return dict(passed=True,path=str(tool),sha256=sha256(tool),version=version.splitlines()[0],
                required_filters=required_filters,filter_listing=filters,
                environment_path=environment['PATH'])


def product_version() -> str:
    """The product version the .app, archive and DMG are named after (2byteasr_version.json)."""
    return json.loads((ROOT/"2byteasr_version.json").read_text(encoding="utf8"))["version"]


def archive_and_relocate(app: Path, output: Path) -> tuple[Path, Path, dict]:
    inventory=bundle_inventory(app)
    (output/"bundle-inventory.json").write_text(json.dumps(inventory,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    run(["/usr/bin/codesign","--verify","--deep","--strict",app],log=output/"signing.log",timeout=90)
    zipped=output/f"2ByteASR-{product_version()}-macos-arm64-experimental.app.zip"
    run(["/usr/bin/ditto","-c","-k","--sequesterRsrc","--keepParent",app,zipped],log=output/"archive.log")
    # Expand the actual deliverable into a different, Unicode location before
    # launching. This checks the archive users will receive, not a copy of the
    # build's already-expanded app.
    moved_parent=output/"relocated/兔白 字幕・移動テスト"
    moved_parent.mkdir(parents=True)
    run(["/usr/bin/ditto","-x","-k",zipped,moved_parent],log=output/"archive.log")
    relocated=moved_parent/app.name
    if bundle_inventory(relocated)!=inventory:
        raise RuntimeError("Unzipped bundle bytes, permissions or symlinks differ")
    run(["/usr/bin/codesign","--verify","--deep","--strict",relocated],log=output/"signing.log",timeout=90)
    return zipped,relocated,{"archive_extracted":True,"relocated_unicode_path":True,
                             "bytes_permissions_symlinks_match":True,"ad_hoc_signature_verified":True}


def native_brand_icon(source: Path, output: Path) -> dict:
    # Native format conversion of the adopted artwork, no replacement design.
    original=source/"assets/2byteasr-icon-transparent.png"
    iconset=output/"2ByteASR.iconset";iconset.mkdir()
    for size in (16,32,128,256,512):
        for scale in (1,2):
            target=iconset/(f"icon_{size}x{size}"+("@2x" if scale==2 else "")+".png")
            run(["/usr/bin/sips","-s","format","png","-z",size*scale,size*scale,original,"--out",target],log=output/"icon.log",timeout=30)
    target=output/"2ByteASR.icns"
    run(["/usr/bin/iconutil","-c","icns",iconset,"-o",target],log=output/"icon.log",timeout=30)
    return {"path":str(target),"sha256":sha256(target),"source":"assets/2byteasr-icon-transparent.png",
            "source_sha256":sha256(original),"scope":"existing adopted brand; internal experimental bundle only"}


def native_engine_module(folder: Path) -> Path:
    found=sorted(folder.glob("twobyte_gpu*.so"))
    if len(found)!=1: raise RuntimeError(f"Expected one compositing kernel in {folder}, found {len(found)}")
    return found[0]


def build_native_engine(source: Path,output: Path) -> dict:
    """The compositing kernel (shape, text, paint and 3D layers) of the sealed snapshot, for the oldest supported macOS.

    The app opens, edits and exports everything else without it, so a kernel that does not build leaves the app to
    be inspected: the receipt says what happened and scripts/macos_ci_status.py fails the run.
    """
    from twobyteasr.system.macos_compatibility import MINIMUM_MACOS
    log=output/"native-engine.log"
    try:
        run([sys.executable,"-X","utf8",source/"scripts/build_native_engine.py","--without-adapter","--target-dir",output/"native-engine"],
            cwd=source,env=dict(os.environ,MACOSX_DEPLOYMENT_TARGET=MINIMUM_MACOS),log=log)
        module=native_engine_module(source/"native/twobyte_engine/artifacts")
        rustc=subprocess.check_output(["rustc","--version"],text=True,timeout=60).strip()
    except (OSError,RuntimeError,subprocess.SubprocessError) as exc:
        return dict(passed=False,error=str(exc),log=log.name)
    return dict(passed=False,path=str(module),sha256=sha256(module),rustc=rustc)


def build_subtitle_search(source: Path,output: Path) -> dict:
    """The program behind 智能查找, from the sealed snapshot. Optional like the kernel: without it the find card has no such option."""
    from twobyteasr.system.macos_compatibility import MINIMUM_MACOS
    log=output/"subtitle-search.log"
    try:
        run([sys.executable,"-X","utf8",source/"scripts/build_subtitle_search.py","--target-dir",output/"subtitle-search"],
            cwd=source,env=dict(os.environ,MACOSX_DEPLOYMENT_TARGET=MINIMUM_MACOS),log=log)
        program=source/"native/subtitle_search/artifacts/subsearch"
        return dict(passed=False,path=str(program),sha256=sha256(program))
    except (OSError,RuntimeError,subprocess.SubprocessError) as exc:
        return dict(passed=False,error=str(exc),log=log.name)


def verify_packaged_search(app: Path,record: dict) -> dict:
    """The program inside the app answers; PyInstaller signs what it copies, so its bytes differ from the built ones."""
    if record.get("error"): return record
    from scripts.build_subtitle_search import check
    program=app/"Contents/Frameworks/native/subsearch"
    try: about=check(program)
    except (OSError,ValueError,subprocess.SubprocessError,SystemExit) as exc: return dict(record,error=str(exc))
    return dict(record,passed=True,packaged=program.relative_to(app).as_posix(),packaged_sha256=sha256(program),**about)


def verify_packaged_engine(app: Path,record: dict) -> dict:
    """The kernel inside the app loads and draws. Without a graphics adapter (a build machine) only the CPU half."""
    if record.get("error"): return record
    from scripts.build_native_engine import check
    try:
        module=native_engine_module(app/"Contents/Frameworks/native")
        about=check(Path(sys.executable),module,adapter=False)
    except (OSError,RuntimeError,subprocess.SubprocessError,SystemExit) as exc:
        return dict(record,error=str(exc))
    # PyInstaller signs what it copies, so these bytes differ from the built ones.
    return dict(record,passed=True,packaged=module.relative_to(app).as_posix(),packaged_sha256=sha256(module),**about)


def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument("--source-sha",required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--runtime",type=Path,help="Existing isolated native CPU venv for packaged-startup QA")
    parser.add_argument("--media-receipt",type=Path,help="Sealed receipt from macos_install_media.py")
    parser.add_argument("--allow-dirty",action="store_true")
    parser.add_argument("--plan",action="store_true")
    args=parser.parse_args(argv)
    lock=json.loads(LOCK.read_text(encoding="utf8"))
    if not re.fullmatch("[0-9a-fA-F]{40}",args.source_sha): raise SystemExit("source-sha must be an exact 40-character commit SHA")
    if args.plan:
        print(json.dumps({"executed":False,"target":"darwin-arm64","lock":lock,
                          "output":str(args.output),"source_sha":args.source_sha,
                          "required_native_actions":["install pinned Python dependencies","verify native media","download hash-locked Node",
                          "npm ci and native Chromium","compositing kernel (Rust, maturin)","subtitle search (Rust)","Studio workers and timeline (cargo --locked)","fresh PyInstaller .app","bundle architecture/relocation checks","packaged startup smoke"]},ensure_ascii=False,indent=2))
        return 0
    problem=native_host_problem()
    if problem: raise SystemExit(problem)
    head=subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip()
    if head.lower()!=args.source_sha.lower(): raise SystemExit("Requested source SHA does not match checkout HEAD")
    dirty=bool(subprocess.check_output(["git","-C",str(ROOT),"status","--porcelain","--untracked-files=all"],text=True).strip())
    if dirty and not args.allow_dirty: raise SystemExit("Checkout is dirty; commit or use explicit --allow-dirty and inspect the fixed snapshot")
    version=json.loads((ROOT/"2byteasr_version.json").read_text(encoding="utf8"))["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+",version): raise SystemExit("2byteasr_version.json must name a release version")
    output=args.output.expanduser().resolve()
    if output.exists(): raise SystemExit("Output already exists; choose a new build directory")
    output.mkdir(parents=True)
    source=output/"source"
    inputs=copy_snapshot(ROOT,source)
    from twobyteasr.diagnostics.build_identity import create_build_metadata
    build_id=version+"-macos-arm64-"+args.source_sha[:12]
    identity=create_build_metadata(ROOT,channel=build_id)
    if identity["git_sha"] != head or identity.get("git_dirty") is not False:
        raise RuntimeError("Studio must come from a clean, fixed checkout")
    identity["studio_tree"]=subprocess.check_output(["git","rev-parse","HEAD^{tree}"],cwd=ROOT,
                                                   text=True,timeout=30).strip()
    metadata=output/"2byteasr_build.json"
    metadata.write_text(json.dumps(identity,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    receipt={"source_identity":identity,"build_id":build_id,"target":"darwin-arm64","macos":platform.mac_ver()[0],
             "python":platform.python_version(),"source_files":inputs,"lock_sha256":sha256(LOCK),
             "developer_id_signed":False,"notarized":False,"native_validation":{}}
    receipt_path=output/"native-build-inputs.json"
    receipt["native_validation"]["app_built"]=False
    receipt["stage"]="source_snapshot_sealed"
    receipt_path.write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    if not args.media_receipt:raise RuntimeError("A verified media installation receipt is required")
    from scripts.macos_media_contract import load_verified_tools
    tools=load_verified_tools(args.media_receipt,LOCK)
    media_record=json.loads(args.media_receipt.read_text('utf8'))
    rebuild=media_record.get('compatibility_rebuilds',{}).get('tesseract',{})
    if rebuild.get('source')!=lock['compatibility_rebuilds']['tesseract'] or not rebuild.get('compiled'):
        raise RuntimeError('The source-built Tesseract compatibility receipt is missing or stale')
    compatibility_libraries=rebuild.get('libraries',[])
    if not compatibility_libraries or any(sha256(Path(item['path']))!=item['sha256'] for item in compatibility_libraries):
        raise RuntimeError('Compiled compatibility library changed')
    receipt['compatibility_libraries']=compatibility_libraries
    receipt['compatibility_rebuilds']=media_record['compatibility_rebuilds']
    from twobyteasr.system.macos_wheels import verify_wheelhouse
    wheelhouse=verify_wheelhouse(ROOT,directory=(args.runtime or Path(sys.prefix)).parent/'cpu-wheelhouse')
    receipt['cpu_wheelhouse']=str(wheelhouse)
    receipt['cpu_wheelhouse_manifest_sha256']=sha256(wheelhouse/'manifest.json')
    receipt.update(stage="native_media_verified",native_tools=tools,
                   media_install_receipt_sha256=sha256(args.media_receipt))
    receipt['selected_media_libraries']=[dict(path=str(path),sha256=sha256(path))
                                       for path in selected_media_libraries(Path(tools['ffmpeg']['path']))]
    receipt_path.write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    archive=output/Path(lock["node"]["url"]).name
    with urllib.request.urlopen(lock["node"]["url"],timeout=60) as response,archive.open("wb") as stream:
        shutil.copyfileobj(response,stream)
    if sha256(archive)!=lock["node"]["sha256"]: raise RuntimeError("Native Node checksum mismatch")
    native=output/"native"
    native.mkdir()
    unpack_verified_node(archive,native)
    node_root=native/"node-v22.16.0-darwin-arm64"
    node=node_root/"bin/node"
    if "arm64" not in subprocess.check_output(["/usr/bin/lipo","-archs",str(node)],text=True).split(): raise RuntimeError("Node is not arm64")
    env=dict(os.environ)
    env["PATH"]=str(node_root/"bin")+os.pathsep+env.get("PATH","")
    run([node_root/"bin/npm","ci","--no-audit","--no-fund"],cwd=source/"renderer",env=env,log=output/"npm-ci.log")
    # Browser selection/download is bound by locked Remotion 4.0.513, rather
    # than copying the developer's Windows browser or host node_modules.
    browser_script=source/"renderer/.macos-prepare-browser.mjs"
    browser_script.write_text("import {ensureBrowser} from '@remotion/renderer'; import fs from 'node:fs'; const r=await ensureBrowser({chromeMode:'headless-shell',logLevel:'info'}); fs.writeFileSync(process.argv[2],JSON.stringify(r,null,2));\n",encoding="utf8")
    run([node,browser_script,output/"native-browser.json"],cwd=source/"renderer",env=env,log=output/"browser-prepare.log")
    browser_script.unlink()
    from twobyteasr.rendering.platform_browser import bundled_browser
    browser=bundled_browser(source/"renderer",platform="darwin",machine="arm64")
    if not browser.is_file() or "arm64" not in subprocess.check_output(["/usr/bin/lipo","-archs",str(browser)],text=True).split(): raise RuntimeError("Native arm64 Chromium was not prepared")
    tools["browser"]={"path":str(browser),"sha256":sha256(browser),"version":subprocess.check_output([str(browser),"--version"],text=True).strip(),"origin":"locked Remotion ensureBrowser"}
    from scripts.macos_compat_native import install_renderer_media
    receipt['renderer_media_compatibility']=install_renderer_media(source/'renderer',output,lock['renderer_media_compatibility'])
    tools["node"]={"path":str(node),"sha256":sha256(node),"version":lock["node"]["version"]}
    receipt["native_tools"]=tools
    receipt["app_icon"]=native_brand_icon(source,output)
    from scripts import macos_studio_core
    receipt["studio_build"]=macos_studio_core.build(source,output,identity,run)
    receipt["native_engine"]=build_native_engine(source,output)
    receipt["subtitle_search"]=build_subtitle_search(source,output)
    receipt["resolved_python_packages"]=subprocess.check_output([sys.executable,"-m","pip","freeze","--all"],text=True).splitlines()
    receipt["native_validation"]["native_dependencies_prepared"]=True
    receipt_path=output/"native-build-inputs.json"
    receipt_path.write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    env.update(TWOBYTEASR_MAC_SOURCE=str(source),TWOBYTEASR_BUILD_METADATA=str(metadata),
               TWOBYTEASR_MAC_BUILD_ROOT=str(output),TWOBYTEASR_MAC_NATIVE_INPUTS=str(receipt_path))
    run([sys.executable,"-m","PyInstaller","--clean","--noconfirm","--distpath",output/"dist",
         "--workpath",output/"pyinstaller",source/"packaging/macos/2byteasr_macos.spec"],env=env,cwd=source,log=output/"pyinstaller.log")
    app=output/"dist/2ByteASR.app"
    executable=app/"Contents/MacOS/2ByteASR"
    if not executable.is_file(): raise RuntimeError("PyInstaller did not produce a native .app")
    native_objects=[]
    for path in app.rglob("*"):
        if path.is_file() and is_macho(path):
            architectures=subprocess.check_output(["/usr/bin/lipo","-archs",str(path)],text=True).strip()
            if "arm64" not in architectures.split(): raise RuntimeError("Non-arm64 binary in bundle: "+str(path))
            linkage=subprocess.check_output(["/usr/bin/otool","-L",str(path)],text=True)
            if any(prefix in linkage for prefix in ("/opt/homebrew/","/usr/local/Cellar/")):
                raise RuntimeError("Unrelocated Homebrew dependency in bundle: "+str(path))
            native_objects.append({"path":path.relative_to(app).as_posix(),"architecture":architectures,"sha256":sha256(path)})
    receipt["native_objects"]=native_objects
    # A lowered plist cannot make precompiled media, Qt or Python extensions
    # compatible. Check every final Mach-O before any deliverable is archived.
    from scripts.macos_binary_audit import audit_tree
    from twobyteasr.system.macos_compatibility import MINIMUM_MACOS
    compatibility=audit_tree(app,arch='arm64',target=MINIMUM_MACOS)
    (output/'binary-compatibility.json').write_text(json.dumps(compatibility,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    if not compatibility['passed']:
        raise RuntimeError('Final app has incompatible native dependencies; see binary-compatibility.json')
    receipt['native_validation']['binary_compatibility']={'passed':True,'minimum_macos':MINIMUM_MACOS,'execution_verified':False}
    receipt["native_engine"]=verify_packaged_engine(app,receipt["native_engine"])
    receipt["subtitle_search"]=verify_packaged_search(app,receipt["subtitle_search"])
    receipt["studio_core"]=macos_studio_core.inspect(app/"Contents/Frameworks/native",identity)
    if not receipt["subtitle_search"]["passed"] or not receipt["native_engine"]["passed"]:
        receipt_path.write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding="utf8")
        raise RuntimeError("Bundled subtitle search and compositing kernel must both pass")
    receipt["native_validation"].update(app_built=True,architecture_and_external_linkage_checked=True)
    # Preserve a real built .app before later model/desktop QA. A failed smoke
    # must not discard a usable artifact or turn it into an empty placeholder.
    receipt_path.write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    zipped,relocated,relocation=archive_and_relocate(app,output)
    receipt["native_validation"]["relocation"]=relocation
    receipt_path.write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    boundary=output.parent
    if "tmp" not in {part.casefold() for part in boundary.parts}:
        raise RuntimeError("Packaged QA requires an explicit disposable tmp boundary")
    try:
        receipt['native_validation']['packaged_media']=verify_packaged_media(
            relocated,lock['media']['ffmpeg'].get('required_filters',[]),finder_environment(boundary/'relocated-media-profile'))
    except Exception as exc:
        receipt['native_validation']['packaged_media']=dict(passed=False,error=str(exc))
        raise
    finally:
        receipt_path.write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    from scripts.macos_startup_contract import verify_relocated_startup
    receipt["native_validation"]["packaged_normal_entry_startup_smoke"]=verify_relocated_startup(
        relocated,boundary,output,finder_environment(boundary/"relocated-startup-profile"))
    receipt["native_validation"].update(model_inference=False,embedded_video=False,studio_full_flow=False,physical_ime=False,human_listening=False,mps_model=False)
    receipt_path.write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    (output/"SHA256SUMS.txt").write_text(sha256(zipped)+"  "+zipped.name+"\n",encoding="utf8")
    artifact={"app_version":version,"build_id":build_id,"target":"darwin-arm64","source_identity":identity,
              "artifact":{"file":zipped.name,"bytes":zipped.stat().st_size,"sha256":sha256(zipped)},
              "developer_id_signed":False,"notarized":False,"platform_materials_complete":False,
              "validation":receipt["native_validation"]}
    (output/"release-artifacts.mac.json").write_text(json.dumps(artifact,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print("Native experimental app built:",zipped)
    return 0


if __name__=="__main__": raise SystemExit(main())
