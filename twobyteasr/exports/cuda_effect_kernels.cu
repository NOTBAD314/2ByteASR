// Kernels of the NVIDIA (CUDA) effect export. Each one copies the arithmetic of the
// CPU route step it replaces, so the two routes give the same picture:
//
//   nv12_to_bgra   swscale's exact NV12 -> BGRA, as display_bgra calls it, in the same integers
//   blend_mask     masked_picture: PIL paste of a colour / grayscale tile through the mask
//   spans          QPainter's coverage of drawImage (blit, rectangle, rasterizeLine or scan converter,
//                  as cuda_effect_route.placement picks): per row, the covered pixels and
//                  the 16.16 source position of the first one (``composite`` reads them)
//   composite      QPainter drawImage with SmoothPixmapTransform (Qt's 16.16 bilinear fetch),
//                  BGRA -> Y'CbCr 4:4:4 BT.709 (the bundled FFmpeg's fixed point),
//                  libass over the caption box, the foreground guard (maskedmerge)
//   chroma_420     FFmpeg's 4:4:4 -> 4:2:0 step (8-tap bicubic, centred) into NV12
//
// Build: python -X utf8 scripts/build_cuda_effect_ptx.py (writes cuda_effect_ptx.py).

typedef unsigned char u8;

extern "C" {

__device__ __forceinline__ int clamp_u8(int v)
{
    return v < 0 ? 0 : (v > 255 ? 255 : v);
}

__global__ void nv12_to_bgra(const u8 *__restrict__ luma, const u8 *__restrict__ chroma, int in_pitch,
                             uchar4 *__restrict__ bgra, int width, int height,
                             int offset, int luma_gain, int v_red, int v_green, int u_green, int u_blue, int left)
{
    int x = blockIdx.x * blockDim.x + threadIdx.x;
    int row = blockIdx.y * blockDim.y + threadIdx.y;
    if (x >= width || row >= height)
        return;
    // Bilinear chroma, centred on its 2 x 2 pixels: 3/4 of its own sample and 1/4 of the next one, both ways.
    // left: the sample sits on the even column, as H.264 and HEVC have it unless they say otherwise, and swscale
    // honours that: an even column takes its own sample, an odd one half of it and half of the next.
    int side = 2 * min(max((x >> 1) + ((left || (x & 1)) ? 1 : -1), 0), (width >> 1) - 1);
    int mine = left ? ((x & 1) ? 64 : 128) : 96, other = 128 - mine;
    const u8 *own = chroma + (row >> 1) * in_pitch;
    const u8 *next = chroma + min(max((row >> 1) + ((row & 1) ? 1 : -1), 0), (height >> 1) - 1) * in_pitch;
    int at = x & ~1;
    int u = ((own[at] * mine + own[side] * other) * 3072 + (next[at] * mine + next[side] * other) * 1024 - (128 << 19) + 512) >> 10;
    int v = ((own[at+1] * mine + own[side+1] * other) * 3072 + (next[at+1] * mine + next[side+1] * other) * 1024 - (128 << 19) + 512) >> 10;
    long long y = (long long)(luma[row * in_pitch + x] * 512 - offset) * luma_gain + (1 << 21);
    bgra[row * width + x] = make_uchar4(clamp_u8((int)((y + (long long)u * u_blue) >> 22)),
                                        clamp_u8((int)((y + (long long)v * v_green + (long long)u * u_green) >> 22)),
                                        clamp_u8((int)((y + (long long)v * v_red) >> 22)), 255);
}

__device__ __forceinline__ int div255(int value)
{
    int t = value + 128;
    return ((t >> 8) + t) >> 8;
}

// mode 0: a flat colour (replace / cover); mode 1: PIL grayscale of the pixel (grade).
__global__ void blend_mask(uchar4 *__restrict__ bgra, int width, int left, int top, int roi_w, int roi_h,
                           const u8 *__restrict__ alpha, int mode, int blue, int green, int red)
{
    int x = blockIdx.x * blockDim.x + threadIdx.x;
    int y = blockIdx.y * blockDim.y + threadIdx.y;
    if (x >= roi_w || y >= roi_h)
        return;
    int a = alpha[y * roi_w + x];
    if (!a)
        return;
    uchar4 *pixel = bgra + (top + y) * width + left + x;
    uchar4 s = *pixel;
    int b = blue, g = green, r = red;
    if (mode == 1) {
        int gray = (s.z * 19595 + s.y * 38470 + s.x * 7471 + 0x8000) >> 16;
        b = g = r = gray;
    }
    int keep = 255 - a;
    *pixel = make_uchar4(div255(s.x * keep + b * a), div255(s.y * keep + g * a),
                         div255(s.z * keep + r * a), 255);
}

// Qt's fetchTransformedBilinear on an opaque picture: vertical then horizontal, 8-bit weights.
__device__ __forceinline__ int qt_lerp(int tl, int tr, int bl, int br, int distx, int disty)
{
    int left = (tl * (256 - disty) + bl * disty) >> 8;
    int right = (tr * (256 - disty) + br * disty) >> 8;
    return (left * (256 - distx) + right * distx) >> 8;
}

// Like QPainter SourceOver on an opaque destination. The padded texture has
// one extra sample at both edges for subpixel translation.
__device__ __forceinline__ uchar4 shape_pixel(const uchar4 *src, int pitch, int dx, int dy, int x, int y)
{
    const uchar4 *p = src + (y + (dy >> 8)) * pitch + x + (dx >> 8);
    uchar4 a = p[0];
    if ((dx | dy) & 255) {
        uchar4 b = p[1], c = p[pitch], d = p[pitch + 1];
        int u = dx & 255, v = dy & 255;
        a = make_uchar4(qt_lerp(a.x,b.x,c.x,d.x,u,v), qt_lerp(a.y,b.y,c.y,d.y,u,v),
                        qt_lerp(a.z,b.z,c.z,d.z,u,v), qt_lerp(a.w,b.w,c.w,d.w,u,v));
    }
    return a;
}

__global__ void shape_over(uchar4 *dst, int width, int height, const uchar4 *src, int pitch, int dx, int dy)
{
    int x = blockIdx.x * blockDim.x + threadIdx.x;
    int y = blockIdx.y * blockDim.y + threadIdx.y;
    if (x >= width || y >= height) return;
    uchar4 a = shape_pixel(src, pitch, dx, dy, x, y);
    if (!a.w) return;
    int i = y * width + x, keep = 255 - a.w;
    uchar4 s = dst[i];
    dst[i] = make_uchar4(a.x + div255(s.x * keep), a.y + div255(s.y * keep),
                         a.z + div255(s.z * keep), 255);
}

// One frame's drawImage; cuda_effect_route.placement fills it.
struct Placement {
    long long seg[4][6];    // mode 0, per QScanConverter line: first row, last row, x of the first row
                            //   (16.16), step per row. mode 3, per rasterizeLine segment: first row,
                            //   last row, left x (16.16), left step, right x (16.16), right step.
    double m[6];            // QSpanData::setupMatrix's inverse: m11 m12 m21 m22 dx dy
    int count, mode, ox, oy, pw, ph;    // mode 1: translated blit at (ox, oy), 2: nothing drawn
};

// One thread per output row; writes left, right, fx, fy, fx2, fy2 (fx2/fy2 at left + 2048,
// where Qt restarts its fixed-point walk). The same arithmetic as cuda_effect_route.qt_rows.
__global__ void spans(int *__restrict__ rows, int width, int height, Placement p)
{
    int row = blockIdx.x * blockDim.x + threadIdx.x;
    if (row >= height)
        return;
    int *out = rows + row * 6;
    if (p.mode == 1) {
        int left = max(0, p.ox), right = min(width, p.ox + p.pw);
        if (row < p.oy || row >= p.oy + p.ph || right <= left) {
            for (int i = 0; i < 6; ++i)
                out[i] = 0;
            return;
        }
        out[0] = left;
        out[1] = right;
        out[2] = (left - p.ox) << 16;
        out[3] = (row - p.oy) << 16;
        out[4] = (left + 2048 - p.ox) << 16;
        out[5] = (row - p.oy) << 16;
        return;
    }
    if (p.mode != 0 && p.mode != 3) {
        for (int i = 0; i < 6; ++i)
            out[i] = 0;
        return;
    }
    long long left = 0, right = 0;
    if (p.mode == 0) {
        long long lo = 1LL << 40, hi = -(1LL << 40);
        for (int e = 0; e < p.count; ++e) {
            if (row < p.seg[e][0] || row > p.seg[e][1])
                continue;
            long long x = (p.seg[e][2] + p.seg[e][3] * (row - p.seg[e][0])) >> 16;
            lo = min(lo, x);
            hi = max(hi, x);
        }
        left = min(max(lo, 0LL), (long long)width);
        right = min(max(hi, 0LL), (long long)width);
    } else {
        for (int s = 0; s < p.count; ++s) {
            if (row < p.seg[s][0] || row > p.seg[s][1])
                continue;
            long long n = row - p.seg[s][0];
            long long x1 = max((p.seg[s][2] + p.seg[s][3] * n) >> 16, 0LL);
            long long x2 = min((p.seg[s][4] + p.seg[s][5] * n) >> 16, (long long)width - 1);
            if (x2 >= x1) {
                left = x1;
                right = x2 + 1;
            }
            break;
        }
    }
    double cy = row + .5;
    double sx = left + .5, sx2 = left + 2048 + .5;
    long long fx = (long long)((p.m[2] * cy + p.m[0] * sx + p.m[4]) * 65536.) - 32768;
    long long fy = (long long)((p.m[3] * cy + p.m[1] * sx + p.m[5]) * 65536.) - 32768;
    long long fx2 = (long long)((p.m[2] * cy + p.m[0] * sx2 + p.m[4]) * 65536.) - 32768;
    long long fy2 = (long long)((p.m[3] * cy + p.m[1] * sx2 + p.m[5]) * 65536.) - 32768;
    bool empty = right <= left;
    out[0] = empty ? 0 : (int)left;
    out[1] = empty ? 0 : (int)right;
    out[2] = (int)fx;
    out[3] = (int)fy;
    out[4] = (int)fx2;
    out[5] = (int)fy2;
}

// rows: per output row {left, right, fx, fy, fx2, fy2}; [left, right) is Qt's span, (fx, fy) its
// 16.16 source position at `left`, (fx2, fy2) at left + 2048 (Qt's fetch buffer restarts there).
// caption: dark and bright are the box's Y, U, V planes drawn by libass on two flat frames.
__global__ void composite(const uchar4 *__restrict__ bgra, int width, int height,
                          const int *__restrict__ rows, int fdx, int fdy,
                          const u8 *__restrict__ guard_alpha,
                          u8 *__restrict__ out_y, int y_pitch, u8 *__restrict__ out_u, u8 *__restrict__ out_v,
                          int box_x, int box_y, int box_w, int box_h,
                          const u8 *__restrict__ dark, const u8 *__restrict__ bright)
{
    int x = blockIdx.x * blockDim.x + threadIdx.x;
    int row = blockIdx.y * blockDim.y + threadIdx.y;
    if (x >= width || row >= height)
        return;
    const int *span = rows + row * 6;
    int b = 0, g = 0, r = 0, guard = 0;
    if (x >= span[0] && x < span[1]) {
        int k = x - span[0];
        int fx, fy;
        if (k >= 2048) {
            k -= 2048;
            fx = span[4] + (int)((unsigned)k * (unsigned)fdx);
            fy = span[5] + (int)((unsigned)k * (unsigned)fdy);
        } else {
            fx = span[2] + (int)((unsigned)k * (unsigned)fdx);
            fy = span[3] + (int)((unsigned)k * (unsigned)fdy);
        }
        int x1 = fx >> 16, y1 = fy >> 16, x2, y2;
        if (x1 < 0) x2 = x1 = 0;
        else if (x1 >= width - 1) x2 = x1 = width - 1;
        else x2 = x1 + 1;
        if (y1 < 0) y2 = y1 = 0;
        else if (y1 >= height - 1) y2 = y1 = height - 1;
        else y2 = y1 + 1;
        int distx = (fx & 0xffff) >> 8, disty = (fy & 0xffff) >> 8;
        uchar4 tl = bgra[y1 * width + x1], tr = bgra[y1 * width + x2];
        uchar4 bl = bgra[y2 * width + x1], br = bgra[y2 * width + x2];
        b = qt_lerp(tl.x, tr.x, bl.x, br.x, distx, disty);
        g = qt_lerp(tl.y, tr.y, bl.y, br.y, distx, disty);
        r = qt_lerp(tl.z, tr.z, bl.z, br.z, distx, disty);
        if (guard_alpha)
            guard = qt_lerp(guard_alpha[y1 * width + x1], guard_alpha[y1 * width + x2],
                            guard_alpha[y2 * width + x1], guard_alpha[y2 * width + x2], distx, disty);
    }
    // The bundled FFmpeg: scale=out_color_matrix=bt709:out_range=tv, format=yuv444p.
    int Y = clamp_u8((5983 * r + 20127 * g + 2032 * b + 540928) >> 15);
    int U = clamp_u8((-1649 * r - 5547 * g + 7196 * b + 2105472) >> 14);
    int V = clamp_u8((14392 * r - 13073 * g - 1320 * b + 4210944) >> 15);
    if (dark && x >= box_x && x < box_x + box_w && row >= box_y && row < box_y + box_h) {
        int i = (row - box_y) * box_w + (x - box_x);
        int n = box_w * box_h;
        // libass on the CPU route is, per sample, picture * T + K; the two flat frames give T and K.
        int y2 = dark[i] + (int)floorf((float)((Y - 16) * (bright[i] - dark[i])) / 219.f + .5f);
        int u2 = dark[n + i] + (int)floorf((float)((U - 16) * (bright[n + i] - dark[n + i])) / 224.f + .5f);
        int v2 = dark[2 * n + i] + (int)floorf((float)((V - 16) * (bright[2 * n + i] - dark[2 * n + i])) / 224.f + .5f);
        y2 = clamp_u8(y2);
        u2 = clamp_u8(u2);
        v2 = clamp_u8(v2);
        if (guard) {
            // maskedmerge(lettered, unlettered, guard)
            y2 = ((256 - guard) * y2 + guard * Y + 128) >> 8;
            u2 = ((256 - guard) * u2 + guard * U + 128) >> 8;
            v2 = ((256 - guard) * v2 + guard * V + 128) >> 8;
        }
        Y = y2;
        U = u2;
        V = v2;
    }
    out_y[row * y_pitch + x] = (u8)Y;
    out_u[row * width + x] = (u8)U;
    out_v[row * width + x] = (u8)V;
}

__constant__ float bicubic_taps[8] = {-0.0140625f, -0.0421875f, 0.1203125f, 0.4359375f,
                                      0.4359375f, 0.1203125f, -0.0421875f, -0.0140625f};

__global__ void chroma_420(const u8 *__restrict__ in_u, const u8 *__restrict__ in_v, int width, int height,
                           u8 *__restrict__ out_uv, int out_pitch)
{
    int cx = blockIdx.x * blockDim.x + threadIdx.x;
    int cy = blockIdx.y * blockDim.y + threadIdx.y;
    if (cx >= width / 2 || cy >= height / 2)
        return;
    float su = 0.f, sv = 0.f;
    for (int j = 0; j < 8; ++j) {
        int yy = min(max(2 * cy - 3 + j, 0), height - 1);
        float hu = 0.f, hv = 0.f;
        for (int i = 0; i < 8; ++i) {
            int xx = min(max(2 * cx - 3 + i, 0), width - 1);
            hu += bicubic_taps[i] * in_u[yy * width + xx];
            hv += bicubic_taps[i] * in_v[yy * width + xx];
        }
        su += bicubic_taps[j] * hu;
        sv += bicubic_taps[j] * hv;
    }
    out_uv[cy * out_pitch + 2 * cx] = (u8)clamp_u8((int)floorf(su + .5f));
    out_uv[cy * out_pitch + 2 * cx + 1] = (u8)clamp_u8((int)floorf(sv + .5f));
}


// Static PNG path. scale -> crop,format=rgba on the reference graph
// negotiates RGBA for the entire split, including the unpainted branch.
// NV12 -> RGB expands chroma horizontally in pairs and vertically with
// bicubic (-0.6) quarter phases. RGB -> 420 averages pairs, then filters
// vertically. Preserve the clipped RGB intermediate even outside the box.
__global__ void static_rgba(const u8 *y, const u8 *uv, int stride, int width, int height,
                            const uchar4 *png, int left, int top, int w, int h, int hd,
                            u8 *out, int pitch, float2 *pairs,
                            const uchar4 *shape, int shape_pitch, int dx, int dy)
{
    int x = 2 * (blockIdx.x * blockDim.x + threadIdx.x);
    int row = blockIdx.y * blockDim.y + threadIdx.y;
    if (x >= width || row >= height) return;
    float u = 0, v = 0;
    #pragma unroll
    for (int i = 0; i < 4; ++i) {
        int line = min(max((row >> 1) + ((row & 1) ? i-1 : 1-i), 0), height/2-1);
        float weight = i == 0 ? -.084375f : i == 1 ? .871875f : i == 2 ? .240625f : -.028125f;
        u += weight * (uv[line*stride+x] - 128);
        v += weight * (uv[line*stride+x+1] - 128);
    }
    float su = 0, sv = 0;
    #pragma unroll
    for (int j = 0; j < 2; ++j) {
        int col = x+j;
        float l = (y[row*stride+col]-16) * 1.164384f;
        int r = clamp_u8(__float2int_rn(l + (hd ? 1.792741f : 1.596027f)*v));
        int g = clamp_u8(__float2int_rn(l - (hd ? .213249f : .391762f)*u - (hd ? .532909f : .812968f)*v));
        int b = clamp_u8(__float2int_rn(l + (hd ? 2.112402f : 2.017232f)*u));
        if (shape) {
            uchar4 a = shape_pixel(shape, shape_pitch, dx, dy, col, row);
            r = a.z + div255(r * (255-a.w));
            g = a.y + div255(g * (255-a.w));
            b = a.x + div255(b * (255-a.w));
        }
        if (png && col >= left && col < left+w && row >= top && row < top+h) {
            uchar4 p = png[(row-top)*w+col-left];
            r = div255(p.x*p.w+r*(255-p.w));
            g = div255(p.y*p.w+g*(255-p.w));
            b = div255(p.z*p.w+b*(255-p.w));
        }
        float lum = hd ? .2126f*r + .7152f*g + .0722f*b : .299f*r + .587f*g + .114f*b;
        out[row*pitch+col] = (u8)__float2int_rn(16.f + .858824f*lum);
        su += (b-lum)*(hd ? .236686f : .247946f);
        sv += (r-lum)*(hd ? .278929f : .313725f);
    }
    pairs[(row*width+x)/2] = make_float2(su,sv);
}

__global__ void static_uv(const float2 *pairs, int width, int height, u8 *out, int pitch)
{
    int cx = blockIdx.x * blockDim.x + threadIdx.x;
    int cy = blockIdx.y * blockDim.y + threadIdx.y;
    if (cx >= width/2 || cy >= height/2) return;
    float u = 128, v = 128;
    #pragma unroll
    for (int i = 0; i < 8; ++i) {
        int row = min(max(2*cy-3+i, 0), height-1);
        float2 p = pairs[row*(width/2)+cx];
        u += p.x*bicubic_taps[i];
        v += p.y*bicubic_taps[i];
    }
    out[cy*pitch+2*cx] = (u8)clamp_u8(__float2int_rn(u));
    out[cy*pitch+2*cx+1] = (u8)clamp_u8(__float2int_rn(v));
}

// A plain moved, scaled or turned clip without Qt (static_caption_zoom.py).
// The same BT.709 / BT.601 arithmetic and rounding as static_rgba, kept as an opaque BGRA picture.
__global__ void static_bgra(const u8 *y, const u8 *uv, int stride, uchar4 *out, int width, int height, int hd)
{
    int x = 2 * (blockIdx.x * blockDim.x + threadIdx.x);
    int row = blockIdx.y * blockDim.y + threadIdx.y;
    if (x >= width || row >= height) return;
    float u = 0, v = 0;
    #pragma unroll
    for (int i = 0; i < 4; ++i) {
        int line = min(max((row >> 1) + ((row & 1) ? i-1 : 1-i), 0), height/2-1);
        float weight = i == 0 ? -.084375f : i == 1 ? .871875f : i == 2 ? .240625f : -.028125f;
        u += weight * (uv[line*stride+x] - 128);
        v += weight * (uv[line*stride+x+1] - 128);
    }
    #pragma unroll
    for (int j = 0; j < 2; ++j) {
        float l = (y[row*stride+x+j]-16) * 1.164384f;
        out[row*width+x+j] = make_uchar4(
            clamp_u8(__float2int_rn(l + (hd ? 2.112402f : 2.017232f)*u)),
            clamp_u8(__float2int_rn(l - (hd ? .213249f : .391762f)*u - (hd ? .532909f : .812968f)*v)),
            clamp_u8(__float2int_rn(l + (hd ? 1.792741f : 1.596027f)*v)), 255);
    }
}

// The first half of ``composite``: QPainter's drawImage with SmoothPixmapTransform, on black.
__global__ void place(const uchar4 *__restrict__ bgra, int width, int height, const int *__restrict__ rows,
                      int fdx, int fdy, uchar4 *__restrict__ out)
{
    int x = blockIdx.x * blockDim.x + threadIdx.x;
    int row = blockIdx.y * blockDim.y + threadIdx.y;
    if (x >= width || row >= height) return;
    const int *span = rows + row * 6;
    uchar4 pixel = make_uchar4(0, 0, 0, 255);
    if (x >= span[0] && x < span[1]) {
        int k = x - span[0], from = 2;
        if (k >= 2048) { k -= 2048; from = 4; }
        int fx = span[from] + (int)((unsigned)k * (unsigned)fdx);
        int fy = span[from+1] + (int)((unsigned)k * (unsigned)fdy);
        int x1 = fx >> 16, y1 = fy >> 16, x2, y2;
        if (x1 < 0) x2 = x1 = 0; else if (x1 >= width-1) x2 = x1 = width-1; else x2 = x1+1;
        if (y1 < 0) y2 = y1 = 0; else if (y1 >= height-1) y2 = y1 = height-1; else y2 = y1+1;
        int distx = (fx & 0xffff) >> 8, disty = (fy & 0xffff) >> 8;
        uchar4 tl = bgra[y1*width+x1], tr = bgra[y1*width+x2], bl = bgra[y2*width+x1], br = bgra[y2*width+x2];
        pixel = make_uchar4(qt_lerp(tl.x, tr.x, bl.x, br.x, distx, disty), qt_lerp(tl.y, tr.y, bl.y, br.y, distx, disty),
                            qt_lerp(tl.z, tr.z, bl.z, br.z, distx, disty), 255);
    }
    out[row*width+x] = pixel;
}
}
