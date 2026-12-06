"""Build scalar alpha passes for animated feather/expansion, in source pixels."""
from .gpu_mask_samples import blur_weights


def stage_count(mask):
    return 1 + (2 if round(mask.expand) else 0) + (2 if mask.feather > 0 else 0) + (2 if mask.edge < 0 else int(mask.edge > 0))


def styled_alpha(i, mask, hook, bindings, helpers):
    passes=[]
    name=f'Raw{i}'
    def save(out):
        return f'//!SAVE {out}\n//!COMPONENTS 1\n'
    passes.append(hook(bindings,helpers+f'vec4 hook(){{return vec4(raw{i}(HOOKED_pos*canvas));}}',extra=save(name)))
    radius=min(64,abs(round(mask.expand)))
    if radius:
        for axis in ('X','Y'):
            offset='ivec2(k,0)' if axis=='X' else 'ivec2(0,k)'
            op='max' if mask.expand>0 else 'min'
            initial='0.0' if mask.expand>0 else '1.0'
            dst=f'Morph{axis}{i}'
            code=f'''vec4 hook(){{
                ivec2 p=ivec2(HOOKED_pos*HOOKED_size),end=ivec2(HOOKED_size)-1;
                float v={initial};
                for(int k=-{radius};k<={radius};k++)v={op}(v,texelFetch({name}_raw,clamp(p+{offset},ivec2(0),end),0).r);
                return vec4(v);
            }}'''
            passes.append(hook([name],code,extra=save(dst)))
            name=dst
    if mask.edge > 0:
        dst=f'Sharp{i}'
        passes.append(hook([name], f'vec4 hook(){{return vec4(clamp(({name}_tex({name}_pos).r-0.5)*{1+mask.edge/32:.6f}+0.5,0.0,1.0));}}', extra=save(dst)))
        name=dst
    for prefix, sigma in [('Smooth', -mask.edge/32), ('Feather', mask.feather)]:
        if sigma <= 0:
            continue
        weights=blur_weights(sigma)
        middle=len(weights)//2
        values=','.join(f'{v:.10f}' for v in weights)
        for axis in ('X','Y'):
            offset='ivec2(k,0)' if axis=='X' else 'ivec2(0,k)'
            dst=f'{prefix}{axis}{i}'
            code=f'''vec4 hook(){{
                const float w[{len(weights)}]=float[]({values});
                ivec2 p=ivec2(HOOKED_pos*HOOKED_size),end=ivec2(HOOKED_size)-1;
                float v=0.0;
                for(int k=-{middle};k<={middle};k++)
                    v+=w[k+{middle}]*texelFetch({name}_raw,clamp(p+{offset},ivec2(0),end),0).r;
                return vec4(v);
            }}'''
            passes.append(hook([name],code,extra=save(dst)))
            name=dst
    return passes,name
