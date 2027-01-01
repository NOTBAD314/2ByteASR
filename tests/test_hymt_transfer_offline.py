"""Offline transport tests. No GUI imports, host files, sockets or model execution."""
import ast
import hashlib
import importlib.util
import io
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class Memory:
    def __init__(self, data=None):
        self.data = data

    def is_file(self):
        return self.data is not None

    def stat(self):
        return types.SimpleNamespace(st_size=len(self.data))

    def open(self, mode):
        owner = self
        class Stream(io.BytesIO):
            def close(self):
                if mode != 'rb':
                    owner.data = self.getvalue()
                super().close()
        stream = Stream(self.data or b'')
        if mode == 'ab':
            stream.seek(0, 2)
        return stream

    def unlink(self, **kw):
        self.data = None

    def write_text(self, data, *args):
        self.data = data.encode()

    def read_text(self, *args):
        if self.data is None:
            raise FileNotFoundError
        return self.data.decode()

    def replace(self, target):
        target.data, self.data = self.data, None


class VirtualPath:
    """A path in one dictionary. Never delegates to the host filesystem."""
    def __init__(self, fs, name):
        self.fs, self.key = fs, name
        self.name = name.rsplit('/', 1)[-1]

    @property
    def parent(self):
        return VirtualPath(self.fs, self.key.rsplit('/', 1)[0])

    def __truediv__(self, name):
        return VirtualPath(self.fs, self.key + '/' + name)

    def with_name(self, name):
        return self.parent / name

    def is_file(self):
        return self.key in self.fs

    exists = is_file

    def stat(self):
        if not self.is_file():
            raise FileNotFoundError
        return types.SimpleNamespace(st_size=len(self.fs[self.key]))

    def mkdir(self, **kw):
        pass

    def rmdir(self):
        pass

    def open(self, mode):
        dest = self
        class Stream(io.BytesIO):
            def close(self):
                if mode != 'rb':
                    dest.fs[dest.key] = self.getvalue()
                super().close()
        if mode == 'rb' and not self.is_file():
            raise FileNotFoundError
        stream = Stream(self.fs.get(self.key, b''))
        if mode == 'ab':
            stream.seek(0, 2)
        return stream

    def read_text(self, *args):
        with self.open('rb') as stream:
            return stream.read().decode()

    def write_text(self, value, *args):
        self.fs[self.key] = value.encode()

    def replace(self, target):
        self.fs[target.key] = self.fs.pop(self.key)

    def rename(self, target):
        for key in list(self.fs):
            if key.startswith(self.key + '/'):
                self.fs[target.key + key[len(self.key):]] = self.fs.pop(key)

    def unlink(self, **kw):
        self.fs.pop(self.key, None)


class Reply(io.BytesIO):
    def __init__(self, data, offset=0, total=8, status=206):
        super().__init__(data)
        self.status = status
        self.headers = {'Content-Range': f'bytes {offset}-{total-1}/{total}',
                        'Content-Length': str(total-offset)}


class Transfer(unittest.TestCase):
    def setUp(self):
        for name in ('twobyteasr', 'twobyteasr.local_models', 'twobyteasr.system'):
            module = types.ModuleType(name)
            module.__path__ = [str(ROOT / name.replace('.', '/'))]
            patcher = patch.dict(sys.modules, {name: module})
            patcher.start()
            self.addCleanup(patcher.stop)
        self.wheel = load('twobyteasr.system.runtime_package_download',
                          'twobyteasr/system/runtime_package_download.py')
        self.wheel.shutil = types.SimpleNamespace(disk_usage=lambda _: types.SimpleNamespace(free=2**40))
        self.mod = load('twobyteasr.local_models.hymt_download',
                        'twobyteasr/local_models/hymt_download.py') if (ROOT / 'twobyteasr/local_models/hymt_download.py').exists() else None
        self.events = []
        self.calls = []
        self.stop = False
        self.paths = Memory(b'old'), Memory(), Memory()
        self.sources = [dict(label='ModelScope', url='https://source.invalid', official=False)]
        self.content = b'abcdefgh'
        self.digest = hashlib.sha256(self.content).hexdigest()

    def check(self):
        if self.stop:
            raise InterruptedError('cancelled')

    def make(self, replies):
        def opener(req, timeout):
            self.calls.append((req.full_url, req.get_header('Range')))
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply
        cls = self.mod.PinnedDownload if self.mod else self.wheel.WheelDownload
        options = dict(expected=8, check=self.check) if self.mod else {}
        dl = cls('.', 'test.gguf', [self.digest], self.sources, opener=opener, quiet=True,
                 family='Hy-MT3', reporter=lambda obj, phase, pos, speed: self.events.append((phase, pos)),
                 sleep=lambda _: None, **options)
        dl.target, dl.partial, dl.sidecar = self.paths
        self.bad = Memory()
        class Folder:
            def mkdir(self, **kw):
                pass
            def __truediv__(folder, name):
                return self.bad
        dl.folder = Folder()
        dl.check = self.check
        dl.expected = 8
        return dl

    def test_interrupted_preserves_target(self):
        with self.assertRaises(RuntimeError):
            self.make([Reply(b'abc')] + [OSError('interrupted')]*3).fetch()
        self.assertEqual(self.paths[1].data, b'abc')
        self.assertEqual(self.paths[0].data, b'old')

    def test_corrupt_never_published(self):
        with self.assertRaisesRegex(RuntimeError, 'SHA-256'):
            self.make([Reply(b'badwrong'), Reply(b'badwrong')]).fetch()
        self.assertEqual(self.paths[0].data, b'old')

    def test_dialog_options(self):
        text = (ROOT / 'twobyteasr/studio/translation_engine_dialog.py').read_text('utf8')
        ast.parse(text)
        for word in ('ModelScope', 'Hugging Face', 'QComboBox', 'ENGINE_ARCHIVE'):
            self.assertIn(word, text, word)


    def test_disconnect_resume_same_job(self):
        self.make([Reply(b'abc'), Reply(b'defgh', 3)]).fetch()
        self.assertEqual([s for _,s in self.calls], ['bytes=0-', 'bytes=3-'])
        self.assertEqual(self.paths[0].data, self.content)
        self.assertIn(('resume', 3), self.events)

    def test_switch_after_reopening(self):
        with self.assertRaises(RuntimeError):
            self.make([Reply(b'abc')] + [OSError('lost')]*3).fetch()
        self.sources = [dict(label='Hugging Face', url='https://other.invalid', official=True)]
        self.make([Reply(b'defgh', 3)]).fetch()
        self.assertEqual(self.calls[-1], ('https://other.invalid/test.gguf', 'bytes=3-'))
        self.assertEqual(self.paths[0].data, self.content)

    def test_no_restart_on_ignored_or_bad_range(self):
        for kind in ('ignored', 'offset', 'length', 'end', 'total', 'encoding', 'html', '416'):
            with self.subTest(kind=kind):
                self.paths[1].data = b'abc'
                resp = Reply(b'defgh', 3)
                if kind == 'ignored':
                    resp = Reply(self.content, status=200)
                elif kind == 'offset':
                    resp.headers['Content-Range'] = 'bytes 2-7/8'
                elif kind == 'length':
                    resp.headers['Content-Length'] = '8'
                elif kind == 'end':
                    resp.headers['Content-Range'] = 'bytes 3-8/8'
                elif kind == 'total':
                    resp.headers['Content-Range'] = 'bytes 3-9/10'
                elif kind == 'encoding':
                    resp.headers['Content-Encoding'] = 'gzip'
                elif kind == 'html':
                    resp.headers['Content-Type'] = 'text/html'
                else:
                    from urllib.error import HTTPError
                    resp = HTTPError('https://test.invalid', 416, '', {'Content-Range':'bytes */2'}, None)
                with self.assertRaises(RuntimeError):
                    self.make([resp]).fetch()
                self.assertEqual(self.paths[1].data, b'abc')
                self.assertEqual(self.paths[0].data, b'old')

    def test_auto_fails_over_without_reset(self):
        self.sources.append(dict(label='Hugging Face', url='https://second.invalid', official=True))
        self.paths[1].data = b'abc'
        self.make([Reply(self.content, status=200), Reply(b'defgh',3)]).fetch()
        self.assertEqual(self.paths[0].data, self.content)
        self.assertEqual(self.calls[-1], ('https://second.invalid/test.gguf','bytes=3-'))

    def test_cancel_download_and_continue(self):
        dl = self.make([Reply(b'abc')])
        def progress(now, position, **kwargs):
            self.stop = True
            self.check()
        dl._progress = progress
        with self.assertRaises(InterruptedError):
            dl.fetch()
        self.assertEqual(self.paths[1].data, b'abc')
        self.assertEqual(self.paths[0].data, b'old')
        self.stop = False
        self.make([Reply(b'defgh',3)]).fetch()
        self.assertEqual(self.paths[0].data, self.content)

    def test_cancel_verification_and_reopen_complete(self):
        self.paths[1].data = self.content
        dl = self.make([])
        def report(obj, phase, pos, speed):
            if phase == 'verify':
                self.stop = True
        dl.reporter = report
        with self.assertRaises(InterruptedError):
            dl.fetch()
        self.assertEqual(self.paths[0].data, b'old')
        self.assertEqual(self.paths[1].data, self.content)
        self.stop = False
        self.make([]).fetch()
        self.assertEqual(self.paths[0].data, self.content)
        self.assertFalse(self.calls)

    def test_hash_mismatch_retained_outside_publish_path(self):
        with self.assertRaisesRegex(RuntimeError, 'SHA-256'):
            self.make([Reply(b'abcdefgh'[::-1])]).fetch()
        self.assertEqual(self.bad.data, b'hgfedcba')
        self.assertEqual(self.paths[0].data, b'old')
        self.make([Reply(self.content, status=200)]).fetch()
        self.assertEqual(self.paths[0].data, self.content)

    def test_reuse_verified_target(self):
        self.paths[0].data = self.content
        self.make([]).fetch()
        self.assertFalse(self.calls)

    def test_offline_exact_bytes(self):
        archive = 'llama-b13368-bin-win-vulkan-x64.zip'
        def read(path, body):
            return self.mod.verified_archive(io.BytesIO(body), path, 'b13368', 8, self.digest, self.check)
        self.assertEqual(read(archive, self.content).read(), self.content)
        for name, body in [(archive.replace('13368','13367'),self.content),
                           (archive,self.content[::-1]),(archive,b'abc'),(archive,self.content+b'x')]:
            with self.assertRaises(ValueError):
                read(name,body)
        self.stop = True
        with self.assertRaises(InterruptedError):
            read(archive,self.content)

    def runtime(self):
        from contextlib import nullcontext
        ns = types.SimpleNamespace
        self.fs = {}
        root = VirtualPath(self.fs, 'home')
        paths = ns(managed_runtime_root=root, model_root=root, install_root=root)
        self.published = {}
        self.crt = ns(CRT_FILES={'ms.dll':'test'}, cpu_runtime_directory=lambda _:root,
                      _files_verified=lambda *_:True, _stage_crt=lambda *_:self.fail('offline CRT fallback'))
        def request(req, timeout):
            self.calls.append((req.full_url, req.get_header('Range')))
            return self.replies.pop(0)
        stubs = {
            'twobyteasr.runtime_paths':ns(get_runtime_paths=lambda:paths),
            'twobyteasr.subtitle_rules.hymt_translation':ns(WORKERS=1, is_hymt=lambda s:'Hy-MT' in s),
            'twobyteasr.system.gpu_room':ns(wanted=lambda *_:lambda fn:fn),
            'twobyteasr.media.vocal_model_download':ns(_open=request),
            'twobyteasr.repository_download':ns(preparation_lock=lambda *a,**kw:nullcontext()),
            'twobyteasr.local_models.haas_runtime':self.crt,
        }
        replace = patch.dict(sys.modules, stubs)
        replace.start()
        self.addCleanup(replace.stop)
        local = load('twobyteasr.local_models.local_translation','twobyteasr/local_models/local_translation.py')
        local.offered = lambda: True
        local.Path = self.wheel.Path = lambda path: Path(path) if isinstance(path, str) else path
        local.shutil = ns(disk_usage=self.wheel.shutil.disk_usage, copyfileobj=lambda r,w:w.write(r.read()),
                          copy2=lambda src,dest:self.fs.update({dest.key:b'CRT'}))
        local.tempfile = ns(TemporaryDirectory=lambda **kw:nullcontext(root / 'tmp'))
        local._write = lambda **kw:self.published.update(kw)
        self.wheel.rank_sources = lambda *_args,**_kw:self.fail('probed another source')
        return local

    def test_model_only_all_sources(self):
        from dataclasses import replace
        local = self.runtime()
        local.engine = lambda: True
        for key in ('7b','7b-q8','1.8b'):
            for choice in ('ModelScope','Hugging Face','hf-mirror'):
                model = replace(next(m for m in local.MODELS if m.key==key), size=8, sha256=self.digest)
                self.assertIn(model.key, ('7b','7b-q8','1.8b'))
                local.MODELS = tuple(model if m.key==key else m for m in local.MODELS)
                self.fs.clear()
                self.fs[model.path.key+'.partial'] = b'abc'
                self.replies = [Reply(b'defgh',3)]
                self.calls.clear()
                local.install(self, lambda *row:self.events.append(row), model, source=choice)
                url = next(s['url'] for s in model.sources if s['label']==choice)
                self.assertEqual(self.calls, [(url+'/'+model.file,'bytes=3-')])
                self.assertEqual(self.fs[model.path.key], self.content)
                self.assertTrue(any(e[0].endswith('resume') and e[2]==choice for e in self.events))
                self.assertTrue(any(e[0].endswith('verify') and e[2]==choice for e in self.events))

    def test_offline_install_and_missing_crt(self):
        import zipfile
        local = self.runtime()
        archive = io.BytesIO()
        with zipfile.ZipFile(archive,'w') as z:
            z.writestr('llama-server.exe', b'not executable')
            z.writestr('other.exe', b'skip')
        file = VirtualPath(self.fs,'input/'+local.ENGINE_ARCHIVE)
        self.fs[file.key] = archive.getvalue()
        local.ENGINE_BYTES = len(archive.getvalue())
        local.ENGINE_SHA256 = hashlib.sha256(archive.getvalue()).hexdigest()
        self.crt._files_verified = lambda *_:False
        with self.assertRaisesRegex(RuntimeError,'未联网'):
            local.install(self,lambda *_:None,archive=file)
        self.assertIsNone(local.engine())
        self.crt._files_verified = lambda *_:True
        local.install(self,lambda *event:self.events.append(event),archive=file)
        self.assertEqual(self.fs[local.engine().key], b'not executable')
        self.assertFalse((local.engine().parent/'other.exe').exists())
        self.assertEqual(self.fs[file.key], archive.getvalue())
        self.assertFalse(self.calls)
        self.assertFalse(self.published)

    def test_reject_before_unpack_or_network(self):
        local = self.runtime()
        file = VirtualPath(self.fs,'input/'+local.ENGINE_ARCHIVE)
        self.fs[file.key] = b'abcdefgh'
        local.ENGINE_BYTES = 8
        with self.assertRaisesRegex(ValueError,'SHA-256'):
            local.install(self,lambda *_:None,archive=file)
        with self.assertRaises(ValueError):
            local.install(self,lambda *_:None,local.MODELS[0],source='other')
        self.assertEqual(self.fs,{file.key:b'abcdefgh'})
        self.assertFalse(self.calls)
        self.assertFalse(self.published)

    def test_engine_then_interrupted_model_then_restart(self):
        import zipfile
        from dataclasses import replace
        local = self.runtime()
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('llama-server.exe', b'memory-only')
        body = archive.getvalue()
        local.ENGINE_BYTES = len(body)
        local.ENGINE_SHA256 = hashlib.sha256(body).hexdigest()
        self.crt._stage_crt = lambda *_: None
        model = replace(local.MODELS[0], size=8, sha256=self.digest)
        local.MODELS = (model,)
        self.fs[model.path.key] = b'old'
        self.replies = [Reply(body, total=len(body)), Reply(b'abc'), Reply(b'wrong',0)]
        report = lambda *e: self.events.append(e)
        with patch.object(self.mod, 'interruptible_sleep', lambda *_: None):
            with self.assertRaises(RuntimeError):
                local.install(self, report, model, source='ModelScope')
        self.assertEqual(self.fs[model.path.key], b'old')
        self.assertEqual(local.partial_bytes(model), 3)
        self.assertTrue(local.engine().is_file())
        self.assertEqual(self.calls[0][0], local.ENGINE_SOURCES[0]['url']+'/'+local.ENGINE_ARCHIVE)
        self.assertIn('modelscope.cn/', self.calls[1][0])
        self.assertTrue(any('运行库' in e[0] for e in self.events))
        self.assertFalse(self.published)
        self.calls.clear()
        self.replies = [Reply(b'defgh', 3)]
        local.install(self, report, model, source='Hugging Face')
        self.assertEqual(len(self.calls), 1)
        self.assertIn('huggingface.co/', self.calls[0][0])
        self.assertEqual(self.calls[0][1], 'bytes=3-')
        self.assertEqual(self.fs[model.path.key], self.content)

    def test_cancel_before_import_commit(self):
        import zipfile
        local = self.runtime()
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('llama-server.exe', b'never-started')
        file = VirtualPath(self.fs, 'input/'+local.ENGINE_ARCHIVE)
        self.fs[file.key] = archive.getvalue()
        local.ENGINE_BYTES = len(archive.getvalue())
        local.ENGINE_SHA256 = hashlib.sha256(archive.getvalue()).hexdigest()
        def cancel(*args):
            self.stop = True
            return True
        self.crt._files_verified = cancel
        with self.assertRaises(InterruptedError):
            local.install(self, lambda *_:None, archive=file)
        self.assertIsNone(local.engine())
        self.assertEqual(self.fs[file.key],archive.getvalue())
        self.assertFalse(self.calls)

    def test_valid_partial_with_incorrect_416_is_not_removed(self):
        from urllib.error import HTTPError
        self.paths[1].data = b'abcde'
        error = HTTPError('https://test.invalid',416,'',{'Content-Range':'bytes */3'},None)
        with self.assertRaises(RuntimeError):
            self.make([error]).fetch()
        self.assertEqual(self.paths[1].data, b'abcde')
        self.assertEqual(self.paths[0].data, b'old')

    def test_local_gguf_validation_does_not_publish_before_activation(self):
        import struct
        local = self.runtime()
        p = VirtualPath(self.fs, 'manual/Hy-MT3.gguf')
        local.open = lambda path,mode:path.open(mode)
        self.fs[p.key] = b'not a model'
        with self.assertRaises(ValueError):
            local.activate_file(p)
        self.assertFalse(self.published)
        self.fs[p.key] = b'GGUF'+struct.pack('<IQQ',3,0,0)
        local.validate_file(p)
        self.assertFalse(self.published)
        local.activate_file(p)
        self.assertEqual(self.published['use'],'file')
        self.assertFalse(self.calls)

    def test_three_pinned_choices(self):
        ns = vars(self.runtime())
        self.assertEqual([m.key for m in ns['MODELS']], ['7b','7b-q8','1.8b'])
        for model in ns['MODELS']:
            for label, host in [('Hugging Face','huggingface.co'),('ModelScope','modelscope.cn'),('hf-mirror','hf-mirror.com')]:
                sources = self.mod.selected_sources(model,label)
                self.assertEqual(len(sources),1)
                self.assertTrue(sources[0]['url'].startswith('https://'+host+'/'))
                self.assertTrue(sources[0]['url'].endswith(model.modelscope_revision if label=='ModelScope' else model.revision))
            self.assertEqual(len(self.mod.selected_sources(model,'auto')),3)
            with self.assertRaises(ValueError):
                self.mod.selected_sources(model,'https://unknown.invalid')
        sources = ns['ENGINE_SOURCES']
        self.assertEqual([s['label'] for s in sources], ['GitHub', 'gh-proxy.org', 'ghproxy.net'])
        self.assertTrue(sources[0]['official'])
        for mirror in sources[1:]:
            self.assertFalse(mirror['official'])
            self.assertEqual(mirror['url'], 'https://' + mirror['label'] + '/' + sources[0]['url'])
            self.assertTrue(mirror['url'].endswith('/' + ns['ENGINE']))

    def test_engine_mirror_resumes_pinned_release_and_rejects_same_size_tampering(self):
        import zipfile
        local = self.runtime()
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w') as package:
            package.writestr('llama-server.exe', b'verified')
        data = archive.getvalue()
        local.ENGINE_BYTES = len(data)
        local.ENGINE_SHA256 = hashlib.sha256(data).hexdigest()
        self.crt._stage_crt = lambda *_: None
        for bad in (True, False):
            self.calls.clear()
            self.events.clear()
            tail = data[4:-1] + bytes([data[-1] ^ int(bad)])
            # A bad range forces a switch, the mirror resumes the official prefix.
            self.replies = [Reply(data[:4], total=len(data)), Reply(data, total=len(data)),
                            Reply(tail, 4, len(data))]
            with patch.object(self.mod, 'interruptible_sleep', lambda *_: None):
                if bad:
                    with self.assertRaisesRegex(RuntimeError, 'SHA-256'):
                        local.install(self, lambda *row: self.events.append(row))
                    self.assertIsNone(local.engine())
                    self.assertTrue(any(key.endswith('.rejected') for key in self.fs))
                else:
                    local.install(self, lambda *row: self.events.append(row))
                    self.assertEqual(self.fs[local.engine().key], b'verified')
                    self.assertIn(('引擎 · 解压与准备运行库', len(data), 'gh-proxy.org'), self.events)
            first, mirror = [s['url'] + '/' + local.ENGINE_ARCHIVE for s in local.ENGINE_SOURCES[:2]]
            self.assertEqual(self.calls, [(first, 'bytes=0-'), (first, 'bytes=4-'), (mirror, 'bytes=4-')])

if __name__ == '__main__':
    unittest.main(verbosity=2)
