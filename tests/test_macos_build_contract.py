# SPDX-License-Identifier: GPL-3.0-only
import json
import platform
import subprocess
import sys
from pathlib import Path
import pytest
import yaml
from scripts import macos_build

ROOT=Path(__file__).resolve().parents[1]


def test_manual_workflow_is_bounded_read_only_and_pinned_to_trusted_source():
    # BaseLoader avoids YAML 1.1 interpreting GitHub's `on` as boolean True.
    workflow=yaml.load((ROOT/".github/workflows/macos-experimental.yml").read_text(encoding="utf8"),Loader=yaml.BaseLoader)
    assert set(workflow["on"])=={"workflow_dispatch"}
    assert workflow["permissions"]=={"contents":"read"}
    assert workflow["concurrency"]["cancel-in-progress"]=="false"
    job=workflow["jobs"]["native-arm64"]
    # macOS14 standard runners retired; production and unchanged-DMG checks
    # remain on explicitly selected Apple Silicon environments; paid labels require owner authorization.
    assert job["runs-on"]=="${{ inputs.app_runner || 'macos-15' }}"
    assert set(workflow["on"]["workflow_dispatch"]["inputs"]["app_runner"]["options"])=={"macos-15","macos-26","macos-15-xlarge","macos-26-xlarge"}
    assert "requires owner authorization" in workflow["on"]["workflow_dispatch"]["inputs"]["app_runner"]["description"]
    assert workflow['jobs']['same-candidate-newer-macos']['runs-on']=="${{ startsWith(inputs.app_runner, 'macos-26') && 'macos-15' || 'macos-26' }}"
    assert int(job["timeout-minutes"])<=100
    checkout=next(step for step in job["steps"] if "uses" in step and "actions/checkout@" in step["uses"])
    assert checkout["with"]["ref"]=="${{ inputs.source_sha }}"
    assert checkout["with"]["persist-credentials"]=="false"
    for step in job["steps"]:
        if "uses" in step: assert len(step["uses"].split("@")[-1])==40
    upload=next(step for step in job["steps"] if "uses" in step and "actions/upload-artifact@" in step["uses"])
    assert int(upload["with"]["retention-days"])<=3
    text=(ROOT/".github/workflows/macos-experimental.yml").read_text(encoding="utf8")
    assert "secrets." not in text
    assert "gh release" not in text and "docker push" not in text
    names=[step.get('name','') for step in job['steps']]
    assert names.index('Acquire, pour and verify pinned official native media')<names.index('Prepare isolated native CPU runtime and build dependencies')
    assert names.index('Fresh native .app, archive, relocate and normal-entry startup')<names.index('Actual native video hardware probe with no software fallback')


def test_app_build_exit_success_does_not_hide_captured_startup_failure(tmp_path,monkeypatch):
    from scripts.macos_ci_status import main,summarize
    root=tmp_path/'tmp/qa';(root/'build').mkdir(parents=True)
    (root/'media').mkdir();(root/'media/media-install.json').write_text('{"passed":true}')
    (root/'build/native-build-inputs.json').write_text(json.dumps(dict(native_validation=dict(app_built=True,
        relocation=dict(bytes_permissions_symlinks_match=True),packaged_normal_entry_startup_smoke=dict(passed=False,error='Captured native crash',artifact_preserved=True)))))
    monkeypatch.setenv('TEST_OUTCOME','success')
    assert summarize(root)['app']=='passed' and summarize(root)['startup']=='failed'
    assert summarize(root)['home_studio']=='not_executed'
    assert main(['--qa-root',str(root),'--enforce'])==1


def test_mac_dependencies_are_target_specific_and_have_official_arm64_evidence():
    text=(ROOT/"packaging/macos/requirements-gui.txt").read_text(encoding="utf8")
    packages=[line for line in text.splitlines() if line and not line.startswith("#")]
    assert not any(line.startswith(("pycaw","comtypes")) for line in packages)
    lock=json.loads((ROOT/"packaging/macos/native-dependencies.lock.json").read_text(encoding="utf8"))
    assert lock["target"]=="darwin-arm64"
    assert lock["node"]["sha256"]=="1d7f34ec4c03e12d8b33481e5c4560432d7dc31a0ef3ff5a4d9a8ada7cf6ecc9"
    assert lock["platform_materials_complete"] is False
    for package in ("torch","torchaudio","PySide6","PyInstaller","av"):
        assert lock["critical_wheel_availability"][package]["arm64_cp310_or_universal"]


def test_native_source_snapshot_does_not_copy_host_binaries_or_private_config(tmp_path):
    for name in ("renderer/src/index.ts","renderer/node_modules/win.dll","tools/mpv/mpv.exe","scripts/macos_build.py",
                 "twobyteasr/system/platform_macos.py","assets/public.svg","assets/secrets.dat","models/weights.pt",
                 "private.2byteproj","2byteasr_version.json","2byteasr_settings.json"):
        path=tmp_path/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text("owned input",encoding="utf8")
    selected=[path.relative_to(tmp_path).as_posix() for path in macos_build.input_paths(tmp_path)]
    assert selected==["2byteasr_version.json","assets/public.svg","renderer/src/index.ts","scripts/macos_build.py","twobyteasr/system/platform_macos.py"]
    output=tmp_path/"snapshot"
    rows=macos_build.copy_snapshot(tmp_path,output)
    assert [row["path"] for row in rows]==selected
    assert all(macos_build.sha256(output/row["path"])==row["sha256"] for row in rows)


def test_the_snapshot_has_the_kernel_sources_without_what_was_built_from_them(tmp_path):
    names=("native/twobyte_engine/Cargo.lock","native/twobyte_engine/crates/tb-py/src/lib.rs","native/twobyte_engine/vendor/hokusai/Cargo.toml",
           "native/twobyte_engine/artifacts/twobyte_gpu.cpython-310-darwin.so","native/twobyte_engine/target/release/x.rlib")
    for name in names:
        path=tmp_path/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text("x",encoding="utf8")
    assert [path.relative_to(tmp_path).as_posix() for path in macos_build.input_paths(tmp_path)]==sorted(names[:3])
    real={path.relative_to(ROOT).as_posix() for path in macos_build.input_paths(ROOT)}
    tracked=subprocess.run(["git","-c","safe.directory=*","-C",str(ROOT),"ls-files","native/twobyte_engine"],capture_output=True,text=True).stdout.split()
    assert tracked and set(tracked)<=real


def test_the_kernel_is_built_from_the_snapshot_for_the_oldest_supported_macos(tmp_path,monkeypatch):
    source,output=tmp_path/"source",tmp_path/"output"
    artifacts=source/"native/twobyte_engine/artifacts";artifacts.mkdir(parents=True);output.mkdir()
    calls=[]
    def run(command,**options):
        calls.append((list(map(str,command)),options))
        (artifacts/"twobyte_gpu.cpython-310-darwin.so").write_bytes(b"kernel")
    monkeypatch.setattr(macos_build,"run",run)
    monkeypatch.setattr(macos_build.subprocess,"check_output",lambda *a,**k:"rustc 1.100.0 (0ef1bc386 2026-11-09)\n")
    record=macos_build.build_native_engine(source,output)
    command,options=calls[0]
    assert command[3]==str(source/"scripts/build_native_engine.py") and "--without-adapter" in command
    assert options["cwd"]==source and options["env"]["MACOSX_DEPLOYMENT_TARGET"]=="14.0"
    assert record["sha256"]==macos_build.sha256(artifacts/"twobyte_gpu.cpython-310-darwin.so") and record["rustc"].startswith("rustc 1.100.0")
    assert record["passed"] is False, "only the copy inside the app counts"

    app=output/"2ByteASR.app";bundled=app/"Contents/Frameworks/native/twobyte_gpu.cpython-310-darwin.so"
    from scripts import build_native_engine
    monkeypatch.setattr(build_native_engine,"check",lambda python,module,*,adapter:dict(version="0.1.0",adapter=None))
    missing=macos_build.verify_packaged_engine(app,record)
    assert missing["passed"] is False and "Expected one compositing kernel" in missing["error"]
    bundled.parent.mkdir(parents=True);bundled.write_bytes(b"signed kernel")
    shipped=macos_build.verify_packaged_engine(app,record)
    assert shipped["passed"] and shipped["packaged"]=="Contents/Frameworks/native/twobyte_gpu.cpython-310-darwin.so"
    def broken(*a,**k):raise SystemExit("cannot draw")
    monkeypatch.setattr(build_native_engine,"check",broken)
    assert macos_build.verify_packaged_engine(app,record)["error"]=="cannot draw"


def test_a_kernel_that_does_not_build_leaves_the_app_and_says_so(tmp_path,monkeypatch):
    def run(*args,**options):raise RuntimeError("Command failed (1); see native-engine.log")
    monkeypatch.setattr(macos_build,"run",run)
    record=macos_build.build_native_engine(tmp_path,tmp_path)
    assert record==dict(passed=False,error="Command failed (1); see native-engine.log",log="native-engine.log")
    assert macos_build.verify_packaged_engine(tmp_path/"2ByteASR.app",record)==record


def test_the_workflow_builds_the_kernel_with_the_toolchain_whose_licenses_are_shipped():
    steps=yaml.load((ROOT/".github/workflows/macos-experimental.yml").read_text(encoding="utf8"),Loader=yaml.BaseLoader)["jobs"]["native-arm64"]["steps"]
    order=[step.get("id") for step in steps]
    assert order.index("kernel_tools")<order.index("build")<order.index("kernel_tests")<order.index("dmg")
    tools=next(step for step in steps if step.get("id")=="kernel_tools")["run"]
    assert 'licenses/native-engine-crates.json' in tools and '["rust_std"]["version"]' in tools and "maturin==" in tools
    tests=next(step for step in steps if step.get("id")=="kernel_tests")["run"]
    named=[word for word in tests.split() if word.startswith("tests/test_")]
    assert named and all((ROOT/name).is_file() for name in named)
    from twobyteasr.playback.gpu_engine import ENVIRONMENT_MODULE
    assert ENVIRONMENT_MODULE+'="$engine"' in tests


def test_non_mac_builder_refuses_before_creating_artifact_directory(tmp_path):
    if sys.platform=="darwin" and platform.machine()=="arm64":pytest.skip("This rejection applies to other hosts")
    output=tmp_path/"unexecuted-app-build"
    with pytest.raises(SystemExit,match="Native Apple Silicon"):
        macos_build.main(["--source-sha","0"*40,"--output",str(output)])
    assert not output.exists()


def test_real_app_spec_selects_arm64_and_does_not_claim_universal_or_developer_id():
    text=(ROOT/"packaging/macos/2byteasr_macos.spec").read_text(encoding="utf8")
    compile(text,str(ROOT/"packaging/macos/2byteasr_macos.spec"),"exec")
    assert "target_arch='arm64'" in text
    assert "codesign_identity=None" in text
    assert "universal2" not in text
    assert "BUNDLE(coll,name='2ByteASR.app'" in text


@pytest.mark.parametrize('failed', ['studio_core', 'studio_install', 'subtitle_search', 'embedded_preview', 'studio_perf', 'edit_save', 'cold_save', 'waveform_stability', 'full_waveform', 'caret_split', 'stable_captions', 'chinese_complete_expression', 'speaker_board', 'timeline_cue_pill'])
def test_final_gate_rejects_failed_native_pixels_or_requested_studio_perf_even_when_other_steps_succeed(tmp_path, failed):
    from scripts.macos_ci_status import main
    root = tmp_path/'tmp/qa'
    receipts = root/'artifacts/receipts'; receipts.mkdir(parents=True)
    (receipts/'artifact-selection.json').write_text(json.dumps({'files': [{'path': 'dmg/real.dmg'}]}))
    record = dict.fromkeys(['studio_core','studio_install','subtitle_search','runtime_identity','media','app','relocation','startup','dmg','blank_project',
                           'edit_save','caret_split','cold_save','waveform_stability','full_waveform','embedded_preview','renderer','studio_perf', 'stable_captions', 'chinese_complete_expression', 'speaker_board', 'timeline_cue_pill'], 'passed')
    record.update(model_requested=False, cloud_mlx_requested=False, studio_perf_requested=True, test_step='success')
    status = root/'ci-status.json'; status.write_text(json.dumps(record))
    assert main(['--qa-root', str(root), '--enforce']) == 0
    record[failed] = 'failed'; status.write_text(json.dumps(record))
    assert main(['--qa-root', str(root), '--enforce']) == 1


def test_windowed_subtitle_worker_restores_private_pipes_before_gui_defaults(tmp_path, monkeypatch):
    import io
    import multiprocessing
    import sys
    from types import SimpleNamespace
    from scripts import macos_launch
    from twobyteasr import runtime_paths
    from twobyteasr.storage import settings
    from twobyteasr.system import macos_compatibility, platform_macos

    existing_settings = tmp_path / 'existing.json'
    existing_settings.write_text('{}', encoding='utf8')
    monkeypatch.setattr(multiprocessing, 'freeze_support', lambda: None)
    monkeypatch.setattr(platform_macos, 'configure_macos_paths', lambda root: None)
    monkeypatch.setattr(runtime_paths, 'user_data_root', lambda: tmp_path / 'profile')
    monkeypatch.setattr(settings, 'project_settings_path', lambda: existing_settings)
    monkeypatch.setattr(macos_compatibility, 'require_compatible', lambda role: None)
    monkeypatch.setattr(macos_compatibility, 'write_startup_diagnostics', lambda *args, **kwargs: None)

    calls = []

    def subtitle_worker():
        assert all(hasattr(getattr(sys, name), 'buffer') for name in ('stdin', 'stdout', 'stderr'))
        calls.append('subtitle worker')
        return 41

    def normal_entry():
        pytest.fail('data-only subtitle worker reached normal GUI entry')

    monkeypatch.setitem(sys.modules, 'twobyteasr.exports.subtitle_export_process', SimpleNamespace(main=subtitle_worker))
    monkeypatch.setitem(sys.modules, 'quick_start', SimpleNamespace(main=normal_entry))
    streams = {fd: io.TextIOWrapper(io.BytesIO(), encoding='utf8') for fd in (0, 1, 2)}
    with monkeypatch.context() as patch:
        patch.setattr(sys, 'platform', 'darwin')
        patch.setattr(sys, 'argv', ['owned.app/Contents/MacOS/2ByteASR', '--subtitle-export-worker'])
        patch.setattr(sys, 'stdin', None)
        patch.setattr(sys, 'stdout', None)
        patch.setattr(sys, 'stderr', None)
        patch.setattr(macos_launch.os, 'dup', lambda fd: fd)
        patch.setattr(macos_launch.os, 'fdopen', lambda fd, *args, **kwargs: streams[fd])
        result = macos_launch.main()
    assert result == 41 and calls == ['subtitle worker']

def test_media_tools_keep_their_own_libraries_over_wheel_copies(tmp_path,monkeypatch):
    # 2026-12-18: OpenCV's wheel copy of libgnutls.30.dylib took the name ffmpeg-full links;
    # the packaged ffmpeg died in dyld. The tools' own closure must be explicit, the selected
    # FFmpeg and rebuilt compatibility libraries keep their names, weak misses are allowed.
    brew=tmp_path/'brew';(brew/'lib').mkdir(parents=True)
    for name in ('libgnutls.30.dylib','libnettle.8.dylib','libavcodec.63.dylib','libtesseract.5.dylib','libother.dylib'):
        (brew/'lib'/name).write_bytes(b'x')
    full=tmp_path/'full';(full/'lib').mkdir(parents=True);(full/'bin').mkdir()
    ffmpeg=full/'bin/ffmpeg';ffmpeg.write_bytes(b'x')
    selected=full/'lib/libavcodec.63.dylib';selected.write_bytes(b'x')
    compat=tmp_path/'compat/libtesseract.5.dylib';compat.parent.mkdir();compat.write_bytes(b'x')
    links={ffmpeg:([('@rpath/libavcodec.63.dylib',False),(str(brew/'lib/libgnutls.30.dylib'),False),
                    ('/usr/lib/libSystem.B.dylib',False),('/missing/libweak.dylib',True)],['@loader_path/../lib']),
           selected:([(str(brew/'lib/libavcodec.63.dylib'),False),(str(brew/'lib/libtesseract.5.dylib'),False)],[]),
           brew/'lib/libgnutls.30.dylib':([('@loader_path/libnettle.8.dylib',False)],[]),
           compat:([('@rpath/libother.dylib',False)],[str(brew/'lib')])}
    monkeypatch.setattr(macos_build,'load_commands',lambda binary:links.get(binary,([],[])))
    chosen=macos_build.media_tool_libraries([ffmpeg],[selected],[compat])
    assert chosen==[brew/'lib/libgnutls.30.dylib',brew/'lib/libother.dylib',brew/'lib/libnettle.8.dylib']
    links[ffmpeg][0].append(('/missing/libhard.dylib',False))
    with pytest.raises(RuntimeError,match='libhard'):
        macos_build.media_tool_libraries([ffmpeg],[selected],[compat])

def test_the_media_tool_libraries_replace_a_wheel_symlink_at_the_top_level(tmp_path):
    gnutls=tmp_path/'brew/libgnutls.30.dylib'
    # Analysis files the wheel's top-level SYMLINK entries under datas, not binaries.
    datas=[('libgnutls.30.dylib','cv2/.dylibs/libgnutls.30.dylib','SYMLINK'),
           ('libavcodec.dylib','renderer/node_modules/x/libavcodec.dylib','SYMLINK')]
    binaries=[('cv2/.dylibs/libgnutls.30.dylib','/site/cv2/.dylibs/libgnutls.30.dylib','BINARY')]
    binaries,datas=macos_build.force_top_level(binaries,datas,[gnutls])
    assert binaries==[('cv2/.dylibs/libgnutls.30.dylib','/site/cv2/.dylibs/libgnutls.30.dylib','BINARY'),('libgnutls.30.dylib',str(gnutls),'BINARY')]
    assert datas==[('libavcodec.dylib','renderer/node_modules/x/libavcodec.dylib','SYMLINK')]
    spec=(ROOT/'packaging/macos/2byteasr_macos.spec').read_text(encoding='utf8')
    assert spec.index('a=Analysis(')<spec.index('a.binaries,a.datas=force_top_level(a.binaries,a.datas,tool_libraries)')<spec.index('COLLECT(exe,a.binaries')
