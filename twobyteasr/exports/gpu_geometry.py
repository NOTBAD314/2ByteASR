"""Generate a bounded OpenCL inverse transform in Studio source coordinates."""
from math import cos, floor, isfinite, radians, sin


def literal(value):
    number = float(value)
    if not isfinite(number):
        raise ValueError('Non-finite video keyframe')
    return f'{number:.12e}f'


def kernel_source(transform, curves, clock_ms, frame_ms, width, height, left_chroma=True):
    lines = []
    for key in ('position_x','position_y','scale_x','scale_y','rotation','opacity','anchor_x','anchor_y'):
        points = curves.get(key, ())
        lines.append(f'float {key} = {literal(points[0][1] if points else transform[key])};')
        for left, right in zip(points, points[1:]):
            if right[0] <= left[0]:
                raise ValueError('Invalid keyframe interval')
            lines.append(f'{{ float u = clamp((ms - {literal(left[0])}) / {literal(right[0]-left[0])}, 0.f, 1.f);')
            ease = {'ease-in':'u*u','ease-out':'u*(2.f-u)',
                    'ease-in-out':'(u<0.5f ? 2.f*u*u : 1.f-2.f*(1.f-u)*(1.f-u))'}.get(left[2], 'u')
            lines.append(f'{key} += {literal(right[1]-left[1])} * ({ease}); }}')
    # Eligibility requires square pixels and identical source/canvas dimensions.
    # Compute inverse rotation in canvas pixels prior to normalizing the axes.
    rotated = bool(curves.get('rotation') or transform['rotation'])
    angle_setup = 'angle_cs=(float2)(cos(radians(rotation)),sin(radians(rotation)));' if rotated else ''
    inverse = ('(float2)(angle_cs.x*delta.x+angle_cs.y*delta.y,'
               '-angle_cs.y*delta.x+angle_cs.x*delta.y)') if rotated else 'delta'
    return f"""
const sampler_t sample_linear = CLK_NORMALIZED_COORDS_FALSE | CLK_ADDRESS_CLAMP_TO_EDGE | CLK_FILTER_LINEAR;
__kernel void transform_frame(__write_only image2d_t dst, unsigned int index, __read_only image2d_t src) {{
    __local float2 origin, step_x, step_y;
    __local float alpha;
    const int2 size=get_image_dim(dst);
    const float2 plane=convert_float2(size);
    const bool chroma=size.x!={width};
    const float2 offset=(float2)(chroma ? {literal(-.25 if left_chroma else 0)} : 0.f,0.f);
    const float2 canvas=(float2)({width}.f,{height}.f);
    if (get_local_id(0)==0 && get_local_id(1)==0) {{
        float ms = {literal(clock_ms)} + index * {literal(frame_ms)};
        {' '.join(lines)}
        float2 inverse_scale=1.f/(float2)(fmax(.01f,scale_x),fmax(.01f,scale_y));
        float2 position=(float2)(position_x,position_y);
        float2 anchor=clamp((float2)(anchor_x,anchor_y),0.f,1.f);
        alpha=clamp(opacity,0.f,1.f);
        {'float2 angle_cs;' if rotated else ''}
        {angle_setup}
        float2 delta=((0.5f+offset)/plane-position)*canvas;
        origin=({inverse}*inverse_scale/canvas+anchor)*plane;
        delta=(float2)(canvas.x/plane.x,0.f);
        step_x={inverse}*inverse_scale/canvas*plane;
        delta=(float2)(0.f,canvas.y/plane.y);
        step_y={inverse}*inverse_scale/canvas*plane;
    }}
    barrier(CLK_LOCAL_MEM_FENCE);
    const int2 pos=(int2)(get_global_id(0),get_global_id(1));
    if (any(pos>=size)) return;
    float2 uv=origin+pos.x*step_x+pos.y*step_y;
    float4 black=(float4)(chroma ? 128.f/255.f : 16.f/255.f);
    float4 color=black;
    if (all(uv>=0.f) && all(uv<plane))
        color=mix(black,read_imagef(src,sample_linear,uv-offset),alpha);
    write_imagef(dst,pos,color);
}}
"""


def affine(transform, width, height):
    angle = radians(transform['rotation'])
    c, s = cos(angle), sin(angle)
    sx, sy = max(.01, transform['scale_x']), max(.01, transform['scale_y'])
    a, b = c/sx, s*height/(width*sx)
    d, e = -s*width/(height*sy), c/sy
    x, y = transform['position_x'], transform['position_y']
    return ((a,b,transform['anchor_x']-a*x-b*y,transform['opacity']),
            (d,e,transform['anchor_y']-d*x-e*y,0))

def raster_edges(pose, width, height):
    """Qt's scan converter consumes 26.6 device coordinates; keep the UV map unrounded."""
    angle = radians(pose['rotation'])
    c,s = cos(angle),sin(angle)
    vertices=[]
    for u,v in ((0,0),(1,0),(1,1),(0,1)):
        x=(u-pose['anchor_x'])*width*max(.01,pose['scale_x'])
        y=(v-pose['anchor_y'])*height*max(.01,pose['scale_y'])
        vertices.extend((floor((width*pose['position_x']+c*x-s*y)*64)/64,
                         floor((height*pose['position_y']+s*x+c*y)*64)/64))
    return vertices[:4],vertices[4:]
