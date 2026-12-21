"""CUDA kernels for NV12 resampling and two-sided motion propagation in the SAM worker."""
from functools import lru_cache

# NVDEC's pitch is independent of the visible frame width. Read only the visible
# NV12 planes. Conversion uses the stream's matrix and range, with bilinear taps.
_COLOUR = r'''
__device__ float sample(const unsigned char *src,int pitch,int w,int h,int stride,float x,float y){
    x=fminf(fmaxf(x,0.f),float(w-1)); y=fminf(fmaxf(y,0.f),float(h-1));
    int i=int(x),j=int(y),u=min(w-1,i+1),v=min(h-1,j+1);
    float a=x-i,b=y-j;
    return ((1-a)*src[j*pitch+i*stride]+a*src[j*pitch+u*stride])*(1-b)
           +((1-a)*src[v*pitch+i*stride]+a*src[v*pitch+u*stride])*b;
}
__device__ unsigned char byteval(float x){return (unsigned char)fminf(255.f,fmaxf(0.f,x+.5f));}
extern "C" __global__ void colour(const unsigned char *y,const unsigned char *uv,
    unsigned char *out,int py,int puv,int w,int h,int ow,int oh,int rec709,int full){
    int n=blockIdx.x*blockDim.x+threadIdx.x;
    if(n>=ow*oh)return;
    float x=(n%ow+.5f)*w/ow-.5f, z=(n/ow+.5f)*h/oh-.5f;
    float l=sample(y,py,w,h,1,x,z);
    float u=sample(uv,puv,w/2,h/2,2,x*.5f-.25f,z*.5f-.25f)-128;
    float v=sample(uv+1,puv,w/2,h/2,2,x*.5f-.25f,z*.5f-.25f)-128;
    if(!full){l=(l-16)*1.16438356f;u*=1.13839286f;v*=1.13839286f;}
    out[3*n]=byteval(l+(rec709?1.5748f:1.402f)*v);
    out[3*n+1]=byteval(l-(rec709?.187324f:.344136f)*u-(rec709?.468124f:.714136f)*v);
    out[3*n+2]=byteval(l+(rec709?1.8556f:1.772f)*u);
}
'''

# Estimate motion from each intermediate picture back to its two bracketing
# anchors. A coarse-to-fine search with a robust colour cost rejects occlusion.
_FLOW = r'''
__device__ int luma(const unsigned char *rgb,int x,int y,int w,int h){
    int i=3*(min(max(y,0),h-1)*w+min(max(x,0),w-1));
    return (rgb[i]+rgb[i+1]*2+rgb[i+2])>>2;
}
extern "C" __global__ void flow(const unsigned char *frame,const unsigned char *ref,
                             float *out,int w,int h,int cols,int rows){
    int n=blockIdx.x*blockDim.x+threadIdx.x;
    if(n>=cols*rows)return;
    int x=(n%cols)*12+6,y=(n/cols)*12+6;
    int dx=0,dy=0;
    int pattern[25];
    #pragma unroll
    for(int k=0;k<25;k++)pattern[k]=luma(frame,x+(k%5-2)*4,y+(k/5-2)*4,w,h);
    int best=1000000;
    for(int step=8; step>=1;step=step==8?2:step/2){
        int sx=dx,sy=dy,rad=step==8?4:2;
        for(int j=-rad;j<=rad;j++)for(int i=-rad;i<=rad;i++){
            int u=sx+i*step,v=sy+j*step;
            int e=(abs(u)+abs(v))/2;
            #pragma unroll
            for(int k=0;k<25;k++){
                int val=luma(ref,x+u+(k%5-2)*4,y+v+(k/5-2)*4,w,h);
                e+=min(40,abs(pattern[k]-val));
            }
            if(e<best){best=e;dx=u;dy=v;}
        }
        if(best==0)break;
    }
    out[3*n]=dx;out[3*n+1]=dy;out[3*n+2]=1.f/(1.f+best*.01f);
}
'''

_WARP = r'''
__device__ float warp_one(const unsigned char *ref,const float *flow,int w,int h,int cols,int rows,
                         int x,int y,float &conf){
    float fx=(x-6.f)/12.f,fy=(y-6.f)/12.f;
    int i=int(floorf(fx)),j=int(floorf(fy));
    float dx=0,dy=0;
    conf=0;
    for(int t=0;t<=1;t++)for(int s=0;s<=1;s++){
        int n=3*(min(max(j+t,0),rows-1)*cols+min(max(i+s,0),cols-1));
        float wt=(1-fabsf(fx-i-s))*(1-fabsf(fy-j-t))*flow[n+2];
        dx+=wt*flow[n];dy+=wt*flow[n+1];conf+=wt;
    }
    float u=x+dx/conf,v=y+dy/conf;
    if(u<0 || u>w-1 || v<0 || v>h-1)return 0.f;
    int a=int(u),b=int(v),c=min(w-1,a+1),d=min(h-1,b+1);
    u-=a;v-=b;
    return ((1-u)*ref[b*w+a]+u*ref[b*w+c])*(1-v)+((1-u)*ref[d*w+a]+u*ref[d*w+c])*v;
}
extern "C" __global__ void warp(const unsigned char *a,const unsigned char *b,const float *fa,const float *fb,
                             unsigned char *out,int w,int h,int cols,int rows,int weight){
    int n=blockIdx.x*blockDim.x+threadIdx.x;
    if(n>=w*h)return;
    float ca,cb;
    float left=warp_one(a,fa,w,h,cols,rows,n%w,n/w,ca),right=warp_one(b,fb,w,h,cols,rows,n%w,n/w,cb);
    ca*=1000-weight;cb*=weight;
    float val=(left*ca+right*cb)/(ca+cb);
    if(fabsf(left-right)>120.f)val=fminf(255.f,fmaxf(0.f,(val-127.5f)*2.5f+127.5f));
    out[n]=(unsigned char)(val+.5f);
}
'''


@lru_cache(None)
def kernels():
    import torch
    return tuple(torch.cuda._compile_kernel(src, name) for src, name in
                 ((_COLOUR, 'colour'), (_FLOW, 'flow'), (_WARP, 'warp')))


class DevicePlane:
    """Read-only use of a PyAV plane. Its AVFrame is held until conversion finishes."""
    def __init__(self, plane):
        self.__cuda_array_interface__ = dict(shape=(plane.height, plane.line_size), typestr='|u1',
                                             data=(plane.buffer_ptr, False), version=2)


def convert(frame, size, matrix, full):
    import torch
    w, h = size
    y, uv = (torch.as_tensor(DevicePlane(p), device='cuda') for p in frame.planes)
    rgb = torch.empty((h,w,3), dtype=torch.uint8, device='cuda')
    kernels()[0](grid=((w*h+255)//256,1,1), block=(256,1,1),
                 args=[y,uv,rgb,y.shape[1],uv.shape[1],frame.width,frame.height,w,h,int(matrix==1),int(full)])
    return rgb


def propagate(frame, left, right, first, last, fraction):
    import torch
    _, flow, warp = kernels()
    h, w = first.shape
    rows, cols = (h+11)//12, (w+11)//12
    fields = torch.empty((2,rows,cols,3), device='cuda')
    for ref, field in zip((left, right), fields):
        flow(grid=((rows*cols+127)//128,1,1), block=(128,1,1), args=[frame,ref,field,w,h,cols,rows])
    out = torch.empty_like(first)
    warp(grid=((w*h+255)//256,1,1),block=(256,1,1),
         args=[first,last,fields[0],fields[1],out,w,h,cols,rows,round(fraction*1000)])
    return out
