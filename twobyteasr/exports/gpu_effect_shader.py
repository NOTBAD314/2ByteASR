"""Job-local libplacebo hooks. Tables are indexed on the worker's output grid."""
from math import ceil
from .cut_frames import HALF
from .gpu_geometry import affine, raster_edges

import numpy as np

from ..timeline.video_keyframes import sampled_transform
from ..timeline.object_masks import ObjectMask, effect_size
from .export_filtergraph import _DEFAULTS


def clean_runs(spec, source, rate, count, cancelled=None, captions=None):
    """The first and last values hold outside authored keys. Physics can outlive a key.

    Effects are read half a millisecond into each frame, like the painter's (``cut_frames``)."""
    masks = spec['masks']
    output = []
    for n in range(count):
        if n%128==0 and cancelled and cancelled():
            raise InterruptedError('已取消 GPU 时间窗准备')
        ms = (source+HALF+n/rate)*1000
        pose = sampled_transform(spec['transform'],spec['effects'],ms)
        text = captions is not None and captions[n] is not None
        active = (bool(spec.get('static_grade')) or text or any(abs(pose[k]-_DEFAULTS[k])>1e-9 for k in ('position_x','position_y','scale_x','scale_y','rotation','opacity','anchor_x','anchor_y'))
                  or any(m['use']=='cutout' or (m['use']!='foreground' or captions is None or text)
                         and m['start_ms']<=ms<m['end_ms'] for m in masks))
        if spec.get('underlay') and any(m['use']=='cutout' and not m['start_ms']<=ms<m['end_ms'] for m in masks):
            active=text
        if output and output[-1][2] == active:
            output[-1] = output[-1][0], n+1, active
        else:
            output.append((n,n+1,active))
    # A single identity sample at a curve endpoint still belongs to the moving
    # window. Starting a separate encoder for that one sample loses throughput.
    for i,(a,b,active) in enumerate(output):
        if not active and b-a<=2 and len(output)>1:
            output[i]=a,b,True
    merged=[]
    for a,b,active in output:
        if merged and merged[-1][2]==active:
            merged[-1]=(merged[-1][0],b,active)
        else:
            merged.append((a,b,active))
    if captions is None:
        return merged
    # Keep dynamic ASS atlases bounded without restarting at every cue.
    windows=[]
    for a,b,active in merged:
        first=a
        seen=set()
        for i in range(a,b):
            key=captions[i]
            if key is None or key in seen:
                continue
            if len(seen)==128:
                windows.append((first,i,active))
                first=i
                seen.clear()
            seen.add(key)
        windows.append((first,b,active))
    return windows


def texture(name, data, fmt, interpolation='NEAREST'):
    height,width = data.shape[:2]
    yield (f'//!TEXTURE {name}\n//!SIZE {width} {height}\n//!FORMAT {fmt}\n'
           f'//!FILTER {interpolation}\n//!BORDER CLAMP\n')
    view = memoryview(np.ascontiguousarray(data)).cast('B')
    for start in range(0, len(view), 128*1024):
        yield view[start:start+128*1024].hex()
    yield '\n'


def table(name, values, *, paired=False):
    data=np.asarray(values,dtype='<f4').reshape(-1,4)
    width=min(len(data),1024)
    result=np.empty((ceil(len(data)/width)*width,4),np.float32)
    result[:len(data)]=data
    tail=len(result)-len(data)
    if tail:
        result[len(data):]=np.tile(data[-2:] if paired else data[-1:],(tail//2 if paired else tail,1))
    # Size is a binding property. Different durations can reuse the same
    # compiled program; a padded final frame holds its two affine rows.
    bound='i=min(i/2,(s.x*s.y)/2-1)*2+i%2;' if paired else 'i=min(i,s.x*s.y-1);'
    lookup=(f'vec4 read{name}(int i){{ivec2 s=textureSize({name},0);{bound}'
            f'return texelFetch({name},ivec2(i%s.x,i/s.x),0);}}\n')
    return texture(name,result.reshape(-1,width,4),'rgba32f'),lookup


def hook(bind, code, *, extra=''):
    return ('//!HOOK MAIN\n//!BIND HOOKED\n'+''.join('//!BIND '+k+'\n' for k in bind)
            +extra+code+'\n')


class Tiles:
    """Shelf-pack coverage and caption pixels. Only unique ROIs occupy device memory."""
    def __init__(self, channels):
        self.channels=channels
        self.rows=[]
        self.x=self.y=self.line=self.width=0

    def put(self,tile):
        from .native_frame_windows import NativeRouteUnavailable
        h,w=tile.shape[:2]
        if max(w,h)>8192:
            raise NativeRouteUnavailable('GPU tile exceeds the supported atlas extent')
        if self.x+w > max(4096,w):
            self.y+=self.line
            self.x=self.line=0
        if (self.y+max(h,self.line))*max(self.width,self.x+w)*self.channels > 24*1024**2 or self.y+h>8192:
            raise NativeRouteUnavailable('GPU effect atlas exceeds the per-window budget')
        location=self.x,self.y
        self.rows.append((location,tile))
        self.x+=w
        self.line=max(self.line,h)
        self.width=max(self.width,self.x)
        return location

    def pixels(self):
        shape=(self.y+self.line,self.width)
        data=np.zeros(shape+((self.channels,) if self.channels>1 else ()),np.uint8)
        for (x,y),tile in self.rows:
            h,w=tile.shape[:2]
            data[y:y+h,x:x+w]=tile
        return data


def shader(spec, source, rate, count, *, captions=None, cancelled=None, output=None):
    from .native_frame_windows import NativeRouteUnavailable
    if count>16384:
        raise NativeRouteUnavailable('GPU sampling table needs a smaller segment')
    w,h=spec['width'],spec['height']
    stamps=[(source+HALF+i/rate)*1000 for i in range(count)]
    poses=[sampled_transform(spec['transform'],spec['effects'],ms) for ms in stamps]
    parts=[]
    lookups=[]
    bindings=[]
    def add_table(name,rows):
        arr = np.asarray(rows,np.float32).reshape(-1,2,4)
        if np.all(arr==arr[0]):
            def vector(row):
                return 'vec4('+','.join(f'{float(value):.9f}' for value in row)+')'
            lookups.append(f'vec4 read{name}(int i){{return (i%2)==0 ? {vector(arr[0,0])} : {vector(arr[0,1])};}}\n')
            return
        tex,lookup=table(name,rows,paired=True)
        parts.append(tex)
        lookups.append(lookup)
        bindings.append(name)
    add_table('Pose',[row for pose in poses for row in affine(pose,w,h)])
    rotated = any(pose['rotation']%360 for pose in poses)
    if rotated:
        add_table('Edges',[row for pose in poses for row in raster_edges(pose,w,h)])
    tiles=Tiles(1)
    masks=[ObjectMask.from_dict(row) for row in spec['masks']]
    from .gpu_mask_samples import sample_mask, gpu_style
    from .gpu_mask_shader import styled_alpha, stage_count
    from .gpu_pen_edges import PenEdges
    morphing=set()
    crossfades=set()
    pen_helpers={}
    for i,mask in enumerate(masks):
        pens=PenEdges((w,h))
        boxes=[]
        rows,morph=sample_mask(mask,stamps,(w,h),tiles,cancelled,pens=pens,cross_boxes=boxes)
        if any(row[0]==6 for row in rows[1::2]):
            crossfades.add(i)
            add_table(f'Box{i}',boxes)
        if pens.edges:
            for name,data in pens.resources(i):
                tex,lookup=table(name,data)
                parts.append(tex)
                lookups.append(lookup)
                bindings.append(name)
            pen_helpers[i]=pens.glsl(i)
        add_table(f'Mask{i}',rows)
        if morph is not None:
            morphing.add(i)
            add_table(f'Bitmap{i}',morph)
    if tiles.rows or morphing:
        parts.append(texture('Coverage',tiles.pixels() if tiles.rows else np.zeros((1,1),np.uint8),'r8'))
        bindings.append('Coverage')
    cap_tiles=Tiles(4)
    if captions:
        cap_rows=[]
        locations={}
        for item in captions:
            if item is None:
                cap_rows.extend([(0,0,0,0),(0,0,0,0)])
                continue
            xy,tile=item
            if id(tile) not in locations:
                locations[id(tile)] = cap_tiles.put(tile)
            cap_rows.extend([(*xy,tile.shape[1],tile.shape[0]),(*locations[id(tile)],0,0)])
        if cap_tiles.rows:
            parts.append(texture('Letter',cap_tiles.pixels(),'rgba8'))
            bindings.append('Letter')
            add_table('Caption',cap_rows)
    # libplacebo's frame uniform advances for each user hook dispatch,
    # including saved intermediate textures, starting at one.
    last_spatial = max((i for i,m in enumerate(masks) if m.use in ('mosaic', 'blur')),default=-1)
    passes = 1 + sum((3 if m.use == 'mosaic' else 2 if m.use == 'blur' else 1) for m in masks[:last_spatial+1]
                     if m.use not in ('foreground','cutout'))
    save_base = bool(spec.get('underlay') and last_spatial>=0)
    if save_base:
        parts.append(hook([], 'vec4 hook(){return HOOKED_tex(HOOKED_pos);}',extra='//!SAVE BaseImage\n'))
        passes+=1
    passes += sum(stage_count(mask) for mask in masks if gpu_style(mask))
    helpers=''.join(lookups)+f'const vec2 canvas=vec2({w}.0,{h}.0);\n'
    helpers+=f'int ordinal(){{return max((int(frame)-1)/{passes},0);}}\n'
    if morphing:
        helpers+="""
        float bitmapSample(vec4 tile,vec2 uv){
            vec2 q=clamp(uv*tile.zw-0.5,vec2(0),tile.zw-1.0);
            ivec2 a=ivec2(tile.xy+floor(q)),b=min(a+1,ivec2(tile.xy+tile.zw)-1);
            vec2 f=fract(q);
            return mix(mix(texelFetch(Coverage,a,0).r,texelFetch(Coverage,ivec2(b.x,a.y),0).r,f.x),
                       mix(texelFetch(Coverage,ivec2(a.x,b.y),0).r,texelFetch(Coverage,b,0).r,f.x),f.y);
        }
        """
    helpers+=''.join(pen_helpers.values())
    for i,mask in enumerate(masks):
        pen=f'if(a.x==5.0)return abs(pen{i}(p,a.z,int(a.w))-a.y);' if i in pen_helpers else ''
        bitmap=('return texelFetch(Coverage,ivec2(p-b.xy+a.zw),0).r;' if tiles.rows else 'return 0.0;')
        morph = (f'if(a.x==4.0){{vec2 uv=(p-b.xy)/(b.zw-b.xy);'
                 f'return abs(mix(bitmapSample(readBitmap{i}(k),uv),bitmapSample(readBitmap{i}(k+1),uv),a.z)-a.y);}}'
                 if i in morphing else '')
        cross=(f'if(a.x==6.0){{vec4 l=readBox{i}(k),r=readBox{i}(k+1);'
               f'float x=0.0,y=0.0;if(all(greaterThanEqual(p,l.xy))&&all(lessThan(p,l.zw))) '
               f'x=bitmapSample(readBitmap{i}(k),(p-l.xy)/(l.zw-l.xy));'
               f'if(all(greaterThanEqual(p,r.xy))&&all(lessThan(p,r.zw))) '
               f'y=bitmapSample(readBitmap{i}(k+1),(p-r.xy)/(r.zw-r.xy));return abs(mix(x,y,a.z)-a.y);}}'
               if i in crossfades else '')
        helpers+=f"""float raw{i}(vec2 p){{
            int k=ordinal()*2; vec4 b=readMask{i}(k), a=readMask{i}(k+1);
            if(a.x==0.0) return 0.0;
            if(any(lessThan(p,b.xy))||any(greaterThanEqual(p,b.zw))) return a.y;
            if(a.x==3.0){{{bitmap}}}
            {morph}
            {pen}
            {cross}
            vec2 q=(2.0*p-b.xy-b.zw)/(b.zw-b.xy);
            float v=(a.x==1.0 || dot(q,q)<=1.0) ? 1.0 : 0.0;
            return abs(v-a.y);
        }}
"""
    raw_helpers=helpers
    for i,mask in enumerate(masks):
        if gpu_style(mask):
            stages,name=styled_alpha(i,mask,hook,bindings,raw_helpers)
            parts.extend(stages)
            bindings.append(name)
            helpers+=(f'float coverage{i}(vec2 p){{if(readMask{i}(ordinal()*2+1).x==0.0)return 0.0;'
                      f'return abs(texelFetch({name}_raw,ivec2(p),0).r-{float(mask.invert):.1f});}}\n')
        else:
            helpers+=f'float coverage{i}(vec2 p){{return raw{i}(p);}}\n'
    # Run each mask on the source before inverse sampling. Keep cutout
    # coverage separately so replacing a later colour cannot restore opacity.
    fused=[]
    for i,mask in enumerate(masks):
        if mask.use in ('cutout','foreground'):
            continue
        extra=[]
        sampling = ''
        if mask.use=='mosaic':
            block=effect_size((w,h), mask.strength, 'mosaic')
            cols,rows=ceil(w/block),ceil(h/block)
            name = f'MosaicRows{i}'
            parts.append(hook([], f"""vec4 hook(){{
                ivec2 cell=ivec2(HOOKED_pos*vec2({cols},{h}));
                float dx={w}.0/{cols}.0;
                int lo=int(floor(cell.x*dx+0.5)), hi=int(floor((cell.x+1)*dx+0.5));
                vec3 sum=vec3(0);for(int x=lo;x<hi;x++)sum+=texelFetch(HOOKED_raw,ivec2(x,cell.y),0).rgb;
                return vec4(sum/float(hi-lo),1);
            }}""", extra=f'//!SAVE {name}\n//!WIDTH {cols}\n//!HEIGHT {h}\n'))
            parts.append(hook([name], f"""vec4 hook(){{
                ivec2 cell=ivec2(HOOKED_pos*vec2({cols},{rows}));
                float dy={h}.0/{rows}.0;
                int lo=int(floor(cell.y*dy+0.5)), hi=int(floor((cell.y+1)*dy+0.5));
                vec3 sum=vec3(0);for(int y=lo;y<hi;y++)sum+=texelFetch({name}_raw,ivec2(cell.x,y),0).rgb;
                return vec4(sum/float(hi-lo),1);
            }}""", extra=f'//!SAVE Mosaic{i}\n//!WIDTH {cols}\n//!HEIGHT {rows}\n'))
            patch=f'texelFetch(Mosaic{i}_raw,ivec2(HOOKED_pos*vec2({cols},{rows})),0).rgb'
            extra=[f'Mosaic{i}']
        elif mask.use == 'blur':
            radius = effect_size((w,h), mask.strength, 'blur')
            name = f'HorizontalBlur{i}'
            parts.append(hook([], f"""vec4 hook(){{
                ivec2 p=ivec2(HOOKED_pos*vec2({w},{h})); vec3 c=vec3(0.0);
                for(int x=-{radius};x<={radius};x++)
                    c+=texelFetch(HOOKED_raw,ivec2(clamp(p.x+x,0,{w-1}),p.y),0).rgb;
                return vec4(c/{2*radius+1}.0,1.0);
            }}""", extra=f'//!SAVE {name}\n'))
            sampling = f"""vec3 blur{i}(vec2 uv){{
                ivec2 p=ivec2(uv*canvas); vec3 c=vec3(0.0);
                for(int y=-{radius};y<={radius};y++)
                    c+=texelFetch({name}_raw,ivec2(p.x,clamp(p.y+y,0,{h-1})),0).rgb;
                return c/{2*radius+1}.0;
            }}\n"""
            patch = f'blur{i}(HOOKED_pos)'
            extra = [name]
        elif mask.use == 'adjust':
            name = f'GradeRamp{i}'
            values = np.ones((1,256,4), np.uint8)*255
            values[0,:,:3] = spec['masks'][i]['_grade_table']
            parts.append(texture(name, values, 'rgba8'))
            bindings.append(name)
            patch = 'vec3(' + ','.join(
                f'texelFetch({name},ivec2(clamp(int(round(c.{ch}*255.0)),0,255),0),0).{ch}'
                for ch in 'rgb') + ')'
        elif mask.use=='grade':
            patch='vec3(dot(c.rgb,vec3(0.299,0.587,0.114)))'
        else:
            color=bytes.fromhex(mask.replacement_color[1:]) if mask.use=='replace' else bytes(3)
            patch='vec3('+','.join(f'{n/255:.9f}' for n in color)+')'
        if i>last_spatial:
            fused.append(f'c.rgb=mix(c.rgb,{patch},coverage{i}(pixel));')
            continue
        parts.append(hook(bindings+extra,helpers+sampling+f'vec4 hook(){{vec4 c=HOOKED_tex(HOOKED_pos);return vec4(mix(c.rgb,{patch},coverage{i}(HOOKED_pos*canvas)),1.0);}}'))
    cuts='*'.join(f'coverage{i}(pixel)' for i,m in enumerate(masks) if m.use=='cutout') or '1.0'
    shields=[i for i,m in enumerate(masks) if m.shields_text]
    guard='0.0'
    for i in shields:
        guard=f'max({guard},coverage{i}(pixel))'
    if any(m.use=='cutout' and m.above_text for m in masks):
        guard = cuts
    elif any(m.use=='cutout' for m in masks):
        guard = f'({guard})*({cuts})'
    # Premultiply each of the four neighbouring source pixels before interpolation.
    # Sampling the colour and the matte independently makes cutout edges bleed.
    cut=any(m.use=='cutout' for m in masks)
    code=helpers+f'float cut(vec2 pixel){{return {cuts};}}\nfloat guard(vec2 pixel){{return {guard};}}\n'
    code+='vec3 sourceColor(ivec2 p,vec2 pixel){vec4 c=texelFetch(HOOKED_raw,p,0);'+''.join(fused)+'return c.rgb;}\n'
    if cut:
        code += """
        vec3 fringeColor(ivec2 pt,vec2 center,float alpha){
            vec3 c=sourceColor(pt,center);
            if(alpha<=0.0 || alpha>=1.0)return c;
            vec3 sum=vec3(0.0);float n=0.0;
            for(int y=-2;y<=2;y++)for(int x=-2;x<=2;x++){
                ivec2 p=clamp(pt+ivec2(x,y),ivec2(0),ivec2(canvas)-1);
                vec2 q=vec2(p)+0.5;
                if(cut(q)>=240.0/255.0){sum+=sourceColor(p,q);n+=1.0;}
            }
            return mix(c,sum/max(n,1.0),(1.0-alpha)*min(1.0,n*255.0/(25.0*48.0)));
        }
        """
    edge_test=""
    if rotated:
        code+="""
        float side(vec2 a,vec2 b,vec2 p){vec2 e=b-a,d=p-a;return e.x*d.y-e.y*d.x;}
        """
        edge_test="""
        vec2 d=min(abs(uv),abs(1.0-uv))*canvas;
        if(min(d.x,d.y)<0.1){
            vec4 q=readEdges(k),r=readEdges(k+1);vec2 p=HOOKED_pos*canvas;
            inside=min(min(side(q.xy,q.zw,p),side(q.zw,r.xy,p)),min(side(r.xy,r.zw,p),side(r.zw,q.xy,p)))>=0.0;
        }
        """
    code+=f'''vec4 hook(){{
        int k=ordinal()*2;vec4 a=readPose(k),b=readPose(k+1);
        vec3 dst=vec3(HOOKED_pos,1.0);vec2 uv=vec2(dot(a.xyz,dst),dot(b.xyz,dst));
        bool inside=all(greaterThanEqual(uv,vec2(0)))&&all(lessThan(uv,vec2(1)));
        {edge_test}
        vec3 rgb=vec3(0.0);float shield=0.0;float coverage=0.0;
        if(inside){{
            vec2 px=uv*canvas;
    '''
    if fused or cut or (cap_tiles.rows and shields):
        code+="""
            vec2 left=floor(px-0.5);vec2 frac=fract(px-0.5);
            for(int y=0;y<2;y++)for(int x=0;x<2;x++){
                ivec2 pt=ivec2(clamp(left+vec2(x,y),vec2(0),canvas-1.0));
                float weight=(x==0?1.0-frac.x:frac.x)*(y==0?1.0-frac.y:frac.y);
                vec2 center=vec2(pt)+0.5;
                float alpha=cut(center);
                rgb+=weight*sourceColor(pt,center)*alpha;
                coverage+=weight*alpha;
                shield+=weight*guard(center);
            }
        """
    else:
        code+='rgb=HOOKED_tex(uv).rgb;'
    if cut:
        code=code.replace('weight*sourceColor(pt,center)*alpha','weight*fringeColor(pt,center,alpha)*alpha')
    code+='rgb*=a.w;shield*=a.w;}'
    if spec.get('underlay'):
        if save_base:
            bindings.append('BaseImage')
        base = 'BaseImage' if save_base else 'HOOKED'
        code+=f'rgb+={base}_tex(HOOKED_pos).rgb*(1.0-coverage*a.w);'
    if cap_tiles.rows:
        code+="""
            vec4 box=readCaption(k),atlas=readCaption(k+1);
            vec2 pixel=floor(HOOKED_pos*canvas)-box.xy;
            if(all(greaterThanEqual(pixel,vec2(0)))&&all(lessThan(pixel,box.zw))){
                vec4 text=texelFetch(Letter,ivec2(pixel+atlas.xy),0);
                rgb=rgb*(1.0-text.a*(1.0-shield))+text.rgb*(1.0-shield);
            }
        """
    parts.append(hook(bindings,code+'return vec4(rgb,1.0);}'))
    def chunks():
        for part in parts:
            if isinstance(part, str):
                yield part
            else:
                yield from part
    if output is None:
        return ''.join(chunks())
    for chunk in chunks():
        if cancelled and cancelled():
            raise InterruptedError('已取消 GPU 着色器准备')
        output.write(chunk)

