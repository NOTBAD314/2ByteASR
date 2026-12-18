"""Verify a reviewed, disabled extension in a separate disposable profile.
Only specific, manually inspected UTF-8 files are accepted. No unreviewed plugin is loaded.
"""
import hashlib
import json
import os
import sys
import shutil
from pathlib import Path

import hands_meter as m
from hands_eval import desktop_empty

REVIEWED={
    'accept2':'5c9c836aefc20bd92bb43bf4b15f78f80f94e1871483e5aaa2e635016c6210a3',
    'accept1':'3f9d06c9dd1c994492aa6c13cad020e6804584f2ec479d55bdcb507511616e8e',
    'final2':'34a939046b1f6740421ef0cf805d37f3286015e088b0d260b3c350b5d466b075',
    'final1':'69d093a0a05d0719ba82b98e6fada74ceb1bae6490871ef41d191b555ae97406',
    'round2':'a3fd1fc79039abfec836527fae264e3727d55fd8158d7c6591fe967092bd8353',
    'round1':'a4c8a095ce1a93c5cb931fb6a1b5f11316cae7ce415a21a0114d2bc5e9e830f5',
    'full1':'cd92c6fd0c7aecbbd4b180a1b1c23ebe0ed7212d7eb4b13052bca0b201504302',
}


def approved(label):
    src=m.OUT/label/'review.txt'
    raw=src.read_text('utf8')
    if hashlib.sha256(src.read_bytes()).hexdigest()!=REVIEWED[label]:
        raise PermissionError('review required')
    return raw


def child(label,folder):
    desktop_empty()
    code=approved(label)
    from twobyteasr.acceptance import bunny_eval as ev
    config=m.settings()
    m.meter('review'+label)
    m.TAG='write_plugin'
    os.environ['TWOBYTEASR_TEST_ROOT']=str(folder/'data')
    from twobyteasr.app import user_overlay_runtime
    original=user_overlay_runtime.OverlayRuntime._run_script
    def verified(self,window,entry):
        from twobyteasr.app import user_overlay
        path=user_overlay.script_path(entry)
        if not path.resolve().is_relative_to(folder.resolve()) or path.read_text('utf8')!=code:
            raise PermissionError('unreviewed script')
        return original(self,window,entry)
    user_overlay_runtime.OverlayRuntime._run_script=verified
    app,window=ev._prepare(config)
    from twobyteasr.test_isolation import require_isolated_paths
    require_isolated_paths(emit=lambda *_:None)
    from twobyteasr.app import user_overlay, bunny_chat
    from twobyteasr.providers import llm_config
    origin=llm_config.read_scoped_api_key
    llm_config.read_scoped_api_key=lambda provider,base_url='': origin(provider,base_url) if (
        provider=='deepseek' and base_url.rstrip('/') in ('https://api.deepseek.com','https://api.deepseek.com/v1')) else ('','')
    llm_config.resolve_api_key=lambda stage: ('','')
    source=m.WORK/'runs'/label/'6/data/local/2ByteASR/user-overlay'
    if not any(p.read_text('utf8')==code for p in (source/'scripts').glob('u*.py')):
        raise PermissionError('not the tested source')
    target=user_overlay.root()
    assert target.resolve().is_relative_to(folder.resolve())
    shutil.copytree(source,target,dirs_exist_ok=True)
    chat=bunny_chat.open_bunny_chat(window)
    measured=json.loads((m.OUT/label/'write_plugin.json').read_text('utf8'))
    chat.action_log[:]=measured['receipts']
    ok,detail=ev._plugin_runs(window,chat)
    result=dict(passed=ok,detail=detail,reviewed=REVIEWED[label])
    print(result)
    (m.OUT/label/'plugin_result.json').write_text(json.dumps(result,ensure_ascii=False),'utf8')
    chat.close_chat()
    window.hide()
    app.processEvents()


if __name__=='__main__':
    from isolated_windows_desktop import run_on_desktop
    label=sys.argv[1]
    approved(label)
    folder=m.WORK/'reviewed'/label
    if len(sys.argv)>2:
        child(label,folder)
    else:
        if folder.exists():
            raise FileExistsError(folder)
        print('one Flash classification estimated below USD 0.01')
        print(run_on_desktop([sys.executable,'-X','utf8','-u',__file__,label,'child'],
                             cwd=m.ROOT,env=dict(os.environ,QT_QPA_PLATFORM='windows'),output=folder,timeout=190))
        print(m.total())

