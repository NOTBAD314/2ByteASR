"""RGB joint bilateral refinement for the mask worker. No build-time CUDA dependency."""
from functools import lru_cache

# The guide is interleaved source RGB8. Confidence outside the transition band
# is preserved; uncertainty is resolved using neighbours close in *colour*.
_KERNEL = r'''
extern "C" __global__ void refine(const float *logits, const unsigned char *rgb,
                                  float *out, int w, int h) {
    int i = blockIdx.x*blockDim.x+threadIdx.x;
    if(i>=w*h) return;
    float z=logits[i];
    if(z>6.f || z< -6.f){out[i]=z>0.f;return;}
    int x=i%w, y=i/w;
    float sum=0.f, weight=0.f;
    for(int dy=-2;dy<=2;dy++) for(int dx=-2;dx<=2;dx++){
        int xx=min(max(x+dx,0),w-1), yy=min(max(y+dy,0),h-1), j=yy*w+xx;
        float r=int(rgb[i*3])-int(rgb[j*3]), g=int(rgb[i*3+1])-int(rgb[j*3+1]),
              b=int(rgb[i*3+2])-int(rgb[j*3+2]);
        float k=__expf(-(r*r+g*g+b*b)/1800.f-(dx*dx+dy*dy)/8.f);
        sum+=k/(1.f+__expf(-logits[j]));
        weight+=k;
    }
    out[i]=fminf(1.f,fmaxf(0.f,(sum/weight-.08f)/.84f));
}
'''


@lru_cache(maxsize=4)
def _kernel(device):
    import torch
    try:
        with torch.cuda.device(device):
            return torch.cuda._compile_kernel(_KERNEL, 'refine')
    except (AttributeError, RuntimeError, OSError, ImportError, ValueError):
        return None


def refine(logits, rgb):
    import torch
    import torch.nn.functional as F
    z = logits.float().contiguous()
    h,w = z.shape[-2:]
    if rgb.shape != (h,w,3) or rgb.dtype != torch.uint8 or z.numel()!=h*w:
        raise ValueError('RGB guide and single-object logits must have the same source extent')
    rgb = rgb.contiguous()
    kernel = _kernel(z.device) if z.is_cuda else None
    if kernel is not None:
        out = torch.empty_like(z)
        kernel(grid=((w*h+255)//256,1,1), block=(256,1,1), args=[z,rgb,out,w,h])
        return out
    guide = rgb.permute(2,0,1)[None].float()
    colours = F.pad(guide,(2,2,2,2),mode='replicate')
    p = F.pad(z.sigmoid(),(2,2,2,2),mode='replicate')
    weight, total = torch.zeros_like(z), torch.zeros_like(z)
    for y in range(5):
        for x in range(5):
            d = (colours[:,:,y:y+h,x:x+w]-guide).square().sum(1,keepdim=True)
            k = (-d/1800 - ((x-2)**2+(y-2)**2)/8).exp()
            weight += k
            total += k*p[:,:,y:y+h,x:x+w]
    out = ((total/weight-.08)/.84).clamp_(0,1)
    return torch.where(z.abs()>6,(z>0).float(),out)

