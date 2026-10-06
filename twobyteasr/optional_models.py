# SPDX-License-Identifier: GPL-3.0-only
"""Pinned optional checkpoints, offline health and revision-specific consent.

The two VibeVoice versions are separate backend identities within one family.
Reading metadata never prepares environments, downloads, or grants consent.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path

VIBEVOICE_KEYS = ('vibevoice_1_5b', 'vibevoice_7b')
OPTIONAL_KEYS = (*VIBEVOICE_KEYS, 'diarizen')
DIARIZEN_NOTICE = (
    'DiariZen v2 的模型权重采用 CC-BY-NC-4.0，上游另有研究用途与许可兼容性说明。'
    '本集成提供本地研究/实验入口，不授予额外商业权利。软件免费并不自动代表所有使用方式符合模型条款。'
    '商业制作、付费服务等用途应核实具体授权；程序不判定字幕输出的法律性质。'
)

def installation_root():
    from .runtime_paths import get_runtime_paths
    return get_runtime_paths().install_root

def metadata(root=None):
    return json.loads((Path(root or installation_root())/'licenses/optional-models/manifest.json').read_text('utf8'))

def component(key, root=None):
    return metadata(root)['components'][key]

def model_path(key):
    from .runtime_paths import resolve_model_dir
    return Path(resolve_model_dir(Path(component(key)['path']).name))

def identity(key, root=None):
    spec=component(key,root)
    return {name:spec[name] for name in ('repository','revision','weights_license','sha256')}

def consent_identity(root=None):
    meta=metadata(root)
    source=Path(root or installation_root())/'licenses/optional-models/diarizen/MODEL_LICENSE'
    data={'model':identity('diarizen',root),'upstream_code':meta['sources']['diarizen']['revision'],
          'license_document_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
          'notice_sha256':hashlib.sha256(DIARIZEN_NOTICE.encode()).hexdigest()}
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()

def _consent_path():
    from .runtime_paths import user_data_root
    return user_data_root()/'model-consents'/'diarizen.json'

def consented(root=None):
    try:return json.loads(_consent_path().read_text('utf8')).get('identity')==consent_identity(root)
    except (OSError,ValueError):return False

def confirm_license(parent, root=None):
    if consented(root):return True
    from PySide6.QtWidgets import QMessageBox
    from .i18n import tr
    answer=QMessageBox.warning(parent,tr('DiariZen v2 可选模型许可'),
        tr(DIARIZEN_NOTICE)+'\n\n'+component('diarizen',root)['revision'],
        QMessageBox.StandardButton.Ok|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)
    if answer != QMessageBox.StandardButton.Ok:return False
    from datetime import datetime,timezone
    path=_consent_path();path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps({'identity':consent_identity(root),'confirmed_at':datetime.now(timezone.utc).isoformat(),
                                    'model':identity('diarizen',root)},ensure_ascii=False,indent=2),'utf8')
    os.replace(temporary,path)
    return True

def readiness(key):
    from .runtime_paths import user_data_root
    from .runtime_registry import resolve_runtime_python
    spec=component(key)
    if os.sys.platform!='win32':return 'platform_unverified'
    for model_key in (key,*spec.get('dependencies',())):
        check=component(model_key);folder=model_path(model_key)
        if not folder.is_dir():return 'missing'
        if any(not (folder/name).is_file() or (folder/name).stat().st_size!=check['integrity_provenance']['files'][name]['size']
               for name in check['required_files']):return 'partial'
    python=resolve_runtime_python(spec['runtime_environment'])
    if not python or not Path(python).is_file():return 'runtime_missing'
    receipt=user_data_root()/'model-readiness'/(key+'.json')
    try: value=json.loads(receipt.read_text('utf8'))
    except (OSError,ValueError):return 'inference_pending'
    if value.get('identity')!=identity(key):return 'inference_pending'
    if value.get('verification_signature')!=verification_signature(key):return 'inference_pending'
    if Path(value.get('runtime','')).resolve()!=Path(python).resolve():return 'inference_pending'
    if value.get('status') in ('FAIL','BLOCKED'):return 'load_failed'
    return 'installed' if value.get('inference_success') else 'inference_pending'

def verification_signature(key,root=None,models_root=None):
    root=Path(root or installation_root());spec=component(key,root);records=[]
    for model_key in (key,*spec.get('dependencies',())):
        check=component(model_key,root)
        folder=Path(models_root)/Path(check['path']).name if models_root else model_path(model_key)
        for name in check['required_files']:
            path=folder/name
            try:stat=path.stat();records.append((model_key,name,stat.st_size,stat.st_mtime_ns))
            except OSError:records.append((model_key,name,None,None))
    for path in (root/'optional_model_worker.py',root/('requirements-'+spec['runtime_environment']+'.lock')):
        records.append((path.name,hashlib.sha256(path.read_bytes()).hexdigest()))
    return hashlib.sha256(json.dumps(records,sort_keys=True).encode()).hexdigest()

def license_details(root=None):
    meta=metadata(root); lines=[]
    from .settings import load_runtime_settings
    from .speaker_strategy import resolve
    settings=load_runtime_settings()[0]
    for key,spec in meta['components'].items():
        lines.extend([spec['repository'], 'Author: '+spec.get('author',''), 'revision: '+spec['revision'],
            'Code: '+spec['code_license']+'; weights: '+spec['weights_license'],
            'Source: https://huggingface.co/'+spec['repository'],
            'Local files: '+', '.join(spec['required_files'])])
        if root is None:
            lines.extend(['State: '+(readiness(key) if key in OPTIONAL_KEYS else str(model_path(key).is_dir()))])
            selected=resolve(settings)=='diarizen' if key=='diarizen' else settings.get('models',{}).get('primary_asr_backend')==key
            lines.append('Selected: '+str(selected))
        lines.append('')
    lines.extend([DIARIZEN_NOTICE, 'PLDA / xvec_transform: CC-BY-4.0.',
                  'Formal redistribution and existing native-library source/license gaps remain pending.'])
    return '\n'.join(lines)

def show_licenses(parent):
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QPlainTextEdit,QPushButton
    from .i18n import tr
    dialog=QDialog(parent);dialog.setWindowTitle(tr('可选模型许可'));dialog.resize(850,680)
    box=QVBoxLayout(dialog);text=QPlainTextEdit();text.setReadOnly(True)
    text.setPlainText(license_details());box.addWidget(text)
    documents=QPushButton(tr('本地许可原文与修改记录'))
    from .license_documents import show_document
    documents.clicked.connect(lambda:show_document(dialog,'licenses/optional-models/README.md'));box.addWidget(documents)
    close=QPushButton(tr('关闭'));close.clicked.connect(dialog.close);box.addWidget(close);dialog.exec()
