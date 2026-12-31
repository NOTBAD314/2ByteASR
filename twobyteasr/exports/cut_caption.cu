// One NV12 surface in, one NV12 surface out. Each libass keyframe stores
// the dark and bright samples of its cropped rectangle in NV12 order.
// Approximate the affine blend in the native code value domain, without
// round-tripping through RGB or applying a luma mask to a chroma sample.
extern "C" __global__ void cut_caption(
    const unsigned char *y, const unsigned char *uv, int source_pitch,
    int width, int height, int left, int top, int w, int h,
    const unsigned char *overlay, unsigned char *target, int pitch)
{
    int col = blockIdx.x * blockDim.x + threadIdx.x;
    int row = blockIdx.y * blockDim.y + threadIdx.y;
    if (col >= width || row >= height + height / 2) return;
    bool chroma = row >= height;
    int v = chroma ? row - height : row;
    int value = (chroma ? uv : y)[v * source_pitch + col];
    if (overlay && col >= left && col < left + w) {
        int local = v - (chroma ? top / 2 : top);
        if (local >= 0 && local < (chroma ? h / 2 : h)) {
            int k = (local + (chroma ? h : 0)) * w + col - left;
            int d = overlay[k];
            int b = overlay[k + w * (h + h / 2)];
            int span = chroma ? 224 : 219;
            value = (span * d + (value - 16) * (b - d) + span / 2) / span;
            value = value < 0 ? 0 : (value > 255 ? 255 : value);
        }
    }
    target[row * pitch + col] = (unsigned char)value;
}
