"""File-local mpv GPU composition for a constant full-clip mask on its bound source."""
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4


class MpvMaskPass:
    def __init__(self):
        self.request = self.confirmed = self.installed = None
        self.check_after = 0.

    def clear(self):
        if self.request is None and (self.installed is None or monotonic() < self.check_after):
            return
        owner = self.request[0] if self.request else self.installed[0]
        self.check_after = monotonic()+.2
        self.request = self.confirmed = None
        old = self.installed
        if old is not None and old[0] is owner:
            def forgotten():
                if self.installed is old and (not owner.running or old[1] != owner._subtitle_binding_epoch):
                    old[2].cleanup()
                    self.installed = None
            accepted = owner._post(lambda: self._remove(owner) if self.installed is old else None,
                                   coalesce_key='studio-mask-remove', on_discard=forgotten)
            if not accepted:
                forgotten()

    def _remove(self, owner):
        installed = self.installed
        if installed is None or installed[0] is not owner:
            return
        _, epoch, folder, path, _ = installed
        if owner.running and epoch == owner._subtitle_binding_epoch:
            active = owner.get_property('file-local-options/glsl-shaders', []) or []
            if path in active:
                owner._send(['set_property','file-local-options/glsl-shaders',[p for p in active if p != path]])
        folder.cleanup()
        if self.installed is installed:
            self.installed = None

    def ready(self, owner, layer, masks):
        """Keep the CPU overlay until mpv reports every installed hook in its actual render passes."""
        if (not callable(getattr(owner,'_post',None)) or not layer or not layer.get('mask_forced_base')
                or not owner.running or getattr(owner,'_preview_scale_requested',1.) != 1.
                or len(masks) != 1):
            self.clear()
            return False
        mask = masks[0]
        if (mask.use not in ('blur','mosaic','cover','replace','grade','cutout') or mask.shields_text
                or len(mask.keys) != 1 or mask.keys[0].shape.kind not in ('rect','ellipse')
                or mask.start_ms > layer.get('source_in_ms',-1) or mask.end_ms < layer.get('source_out_ms',2**63)
                or layer.get('transition_fx') or layer['effects'].get('redactions')):
            self.clear()
            return False
        w,h = int(layer.get('source_w') or 0),int(layer.get('source_h') or 0)
        if w <= 0 or h <= 0:
            self.clear()
            return False
        key = (owner,owner._subtitle_binding_epoch,layer['source_path'],mask,w,h)
        if self.request == key:
            if self.confirmed == key:
                return True
            if self.installed and self.installed[0] is owner and monotonic() >= self.check_after:
                self.check_after = monotonic()+.15
                owner._post(lambda:self._check(key),coalesce_key='studio-mask-check')
            return False
        self.clear()
        self.request = key
        owner._post(lambda:self._install(key),coalesce_key='studio-mask-install')
        return False

    def _install(self, key):
        owner,epoch,source,mask,w,h = key
        if self.request != key or epoch != owner._subtitle_binding_epoch:
            return
        if self.installed:
            self._remove(self.installed[0])
        if (owner.get_property('current-vo') != 'gpu-next'
                or Path(owner.get_property('path') or '') != Path(source)
                or owner.get_property('file-local-options/glsl-shaders', [])):
            return
        params = owner.get_property('video-out-params',{}) or {}
        if ((params.get('w'),params.get('h')) != (w,h) or params.get('rotate',0)
                or params.get('gamma','') in ('pq','hlg') or params.get('alpha','none') != 'none' or params.get('par',1) != 1
                or params.get('crop-w', w) != w or params.get('crop-h',h) != h):
            return
        from ..exports.gpu_effect_shader import shader
        from ..exports.export_filtergraph import _DEFAULTS
        spec = dict(width=w,height=h,transform=_DEFAULTS,effects={},masks=[mask.to_dict()])
        program = shader(spec,Fraction(mask.start_ms,1000),Fraction(1),1)
        marker = 'StudioMask'+uuid4().hex[:12]
        parts = program.split('//!HOOK MAIN\n')
        names = [marker+str(i) for i in range(1,len(parts))]
        program = parts[0]+''.join('//!HOOK MAIN\n//!DESC '+name+'\n'+part for name,part in zip(names,parts[1:]))
        folder = TemporaryDirectory(prefix='studio-mask-glsl-')
        path = str(Path(folder.name)/'mask.glsl')
        try:
            Path(path).write_text(program,encoding='utf8')
            if self.request != key:
                folder.cleanup()
                return
            owner._send(['set_property','file-local-options/glsl-shaders',[path]])
        except Exception:
            folder.cleanup()
            raise
        self.installed = (owner,epoch,folder,path,names)
        self.deadline = monotonic()+1.5
        if self.request != key:
            self._remove(owner)
        else:
            self._check(key)

    def _check(self, key):
        if self.request != key or not self.installed:
            return
        owner = key[0]
        passes = owner.get_property('vo-passes',{}) or {}
        shown = ' '.join(row.get('desc','') for row in passes.get('fresh',()))
        if self.request == key and all(name in shown for name in self.installed[-1]):
            self.confirmed = key
        elif monotonic() > self.deadline:
            self._remove(owner)

