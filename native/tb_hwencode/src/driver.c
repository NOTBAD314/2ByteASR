// Narrow interface to NVENC's versioned C structs, unions and bitfields.
// The Rust owner keeps the D3D12 objects alive, drives the FIFO and waits
// on the output fence before locking a compressed packet.
#define WIN32_LEAN_AND_MEAN
#include <stdint.h>
#include <stdio.h>
#include "nvEncodeAPI.h"

typedef struct {
    NV_ENC_REGISTERED_PTR texture;
    NV_ENC_REGISTERED_PTR buffer;
    NV_ENC_INPUT_RESOURCE_D3D12 in;
    NV_ENC_OUTPUT_RESOURCE_D3D12 out;
    int locked;
} Surface;

typedef struct {
    HMODULE dll;
    NV_ENCODE_API_FUNCTION_LIST api;
    void *encoder;
    uint32_t width, height, count;
    char error[512];
    Surface slots[];
} Session;

static int fail(Session *s, const char *where, int code) {
    const char *why = NULL;
    if (s->encoder && s->api.nvEncGetLastErrorString)
        why = s->api.nvEncGetLastErrorString(s->encoder);
    snprintf(s->error, sizeof s->error, "%s (%d)%s%s", where, code,
             why ? ": " : "", why ? why : "");
    return -1;
}

#define CHECK(where, call) do { \
    NVENCSTATUS result = (call); \
    if (result != NV_ENC_SUCCESS) return fail(s, where, result); \
} while (0)

const char *tb_nv_error(Session *s) { return s->error; }

Session *tb_nv_alloc(uint32_t count) {
    if (!count || count > 16) return NULL;
    Session *s = calloc(1, sizeof(Session) + count * sizeof(Surface));
    if (s) s->count = count;
    return s;
}

int tb_nv_open(Session *s, void *device, uint32_t width, uint32_t height,
               uint32_t fps_num, uint32_t fps_den, uint32_t bitrate,
               uint32_t vbr, uint32_t maximum, uint8_t quality) {
    s->dll = LoadLibraryExW(L"nvEncodeAPI64.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!s->dll) return fail(s, "nvEncodeAPI64.dll", (int)GetLastError());
    typedef NVENCSTATUS (NVENCAPI *GetVersion)(uint32_t *);
    typedef NVENCSTATUS (NVENCAPI *GetApi)(NV_ENCODE_API_FUNCTION_LIST *);
    GetVersion version = (GetVersion)GetProcAddress(s->dll, "NvEncodeAPIGetMaxSupportedVersion");
    GetApi create = (GetApi)GetProcAddress(s->dll, "NvEncodeAPICreateInstance");
    if (!version || !create) return fail(s, "NVENC exports unavailable", (int)GetLastError());
    uint32_t supported = 0;
    CHECK("NvEncodeAPIGetMaxSupportedVersion", version(&supported));
    if (supported < ((NVENCAPI_MAJOR_VERSION << 4) | NVENCAPI_MINOR_VERSION))
        return fail(s, "NVENC driver requires API 13.0, supported", (int)supported);
    s->api.version = NV_ENCODE_API_FUNCTION_LIST_VER;
    CHECK("NvEncodeAPICreateInstance", create(&s->api));
    NV_ENC_OPEN_ENCODE_SESSION_EX_PARAMS open = {0};
    open.version = NV_ENC_OPEN_ENCODE_SESSION_EX_PARAMS_VER;
    open.device = device;
    open.deviceType = NV_ENC_DEVICE_TYPE_DIRECTX;
    open.apiVersion = NVENCAPI_VERSION;
    void *opened = NULL;
    CHECK("D3D12 nvEncOpenEncodeSessionEx",
          s->api.nvEncOpenEncodeSessionEx(&open, &opened));
    if (!opened) return fail(s, "missing NVENC session", -1);
    s->encoder = opened;

    NV_ENC_INITIALIZE_PARAMS init = {0};
    init.version = NV_ENC_INITIALIZE_PARAMS_VER;
    init.encodeGUID = NV_ENC_CODEC_H264_GUID;
    init.presetGUID = NV_ENC_PRESET_P4_GUID;
    init.tuningInfo = NV_ENC_TUNING_INFO_LOW_LATENCY;
    init.maxEncodeWidth = init.encodeWidth = init.darWidth = s->width = width;
    init.maxEncodeHeight = init.encodeHeight = init.darHeight = s->height = height;
    init.frameRateNum = fps_num;
    init.frameRateDen = fps_den;
    init.enablePTD = 1;
    init.bufferFormat = NV_ENC_BUFFER_FORMAT_NV12;

    NV_ENC_PRESET_CONFIG preset = {0};
    preset.version = NV_ENC_PRESET_CONFIG_VER;
    preset.presetCfg.version = NV_ENC_CONFIG_VER;
    CHECK("H.264 preset", s->api.nvEncGetEncodePresetConfigEx(
        s->encoder, init.encodeGUID, init.presetGUID, init.tuningInfo, &preset));
    NV_ENC_CONFIG *cfg = init.encodeConfig = &preset.presetCfg;
    cfg->version = NV_ENC_CONFIG_VER;
    cfg->profileGUID = NV_ENC_H264_PROFILE_HIGH_GUID;
    cfg->gopLength = (uint32_t)((2ull * fps_num + fps_den - 1) / fps_den);
    cfg->frameIntervalP = 1;  // no B pictures: decode order = presentation order
    if (!vbr) {
        cfg->rcParams.rateControlMode = NV_ENC_PARAMS_RC_CBR;
        cfg->rcParams.averageBitRate = bitrate;
        cfg->rcParams.maxBitRate = bitrate;
    } else {
        cfg->rcParams.rateControlMode = NV_ENC_PARAMS_RC_VBR;
        cfg->rcParams.averageBitRate = bitrate;
        cfg->rcParams.maxBitRate = maximum;
        cfg->rcParams.targetQuality = quality;
        cfg->rcParams.targetQualityLSB = 0;
        if (quality) {
            // Target CQ uses no average bitrate, VBV limit or peak cap.
            cfg->rcParams.vbvBufferSize = 0;
            cfg->rcParams.vbvInitialDelay = 0;
        }
    }
    cfg->rcParams.enableLookahead = 0;
    cfg->rcParams.lookaheadDepth = 0;
    cfg->rcParams.zeroReorderDelay = 1;
    NV_ENC_CONFIG_H264 *h = &cfg->encodeCodecConfig.h264Config;
    h->idrPeriod = cfg->gopLength;
    h->repeatSPSPPS = 1;
    h->outputAUD = 1;
    NV_ENC_CONFIG_H264_VUI_PARAMETERS *vui = &h->h264VUIParameters;
    vui->videoSignalTypePresentFlag = 1;
    vui->videoFormat = NV_ENC_VUI_VIDEO_FORMAT_UNSPECIFIED;
    vui->videoFullRangeFlag = 0;
    vui->colourDescriptionPresentFlag = 1;
    vui->colourPrimaries = NV_ENC_VUI_COLOR_PRIMARIES_BT709;
    vui->transferCharacteristics = NV_ENC_VUI_TRANSFER_CHARACTERISTIC_BT709;
    vui->colourMatrix = NV_ENC_VUI_MATRIX_COEFFS_BT709;
    vui->chromaSampleLocationFlag = 1;
    vui->chromaSampleLocationTop = vui->chromaSampleLocationBot = 1; // 2x2 center
    CHECK("nvEncInitializeEncoder", s->api.nvEncInitializeEncoder(s->encoder, &init));
    return 0;
}

int tb_nv_register(Session *s, uint32_t i, void *texture, void *buffer,
                   uint32_t capacity, void *ready, void *done) {
    if (i >= s->count) return fail(s, "invalid registration index", -1);
    Surface *slot = &s->slots[i];
    slot->in.version = NV_ENC_INPUT_RESOURCE_D3D12_VER;
    slot->in.inputFencePoint.version = NV_ENC_FENCE_POINT_D3D12_VER;
    slot->in.inputFencePoint.pFence = ready;
    slot->in.inputFencePoint.bWait = 1;
    slot->out.version = NV_ENC_OUTPUT_RESOURCE_D3D12_VER;
    slot->out.outputFencePoint.version = NV_ENC_FENCE_POINT_D3D12_VER;
    slot->out.outputFencePoint.pFence = done;
    slot->out.outputFencePoint.bSignal = 1;
    NV_ENC_REGISTER_RESOURCE reg = {0};
    reg.version = NV_ENC_REGISTER_RESOURCE_VER;
    reg.resourceType = NV_ENC_INPUT_RESOURCE_TYPE_DIRECTX;
    reg.width = s->width;
    reg.height = s->height;
    reg.resourceToRegister = texture;
    reg.bufferFormat = NV_ENC_BUFFER_FORMAT_NV12;
    reg.bufferUsage = NV_ENC_INPUT_IMAGE;
    reg.pInputFencePoint = &slot->in.inputFencePoint;
    CHECK("register NV12 input", s->api.nvEncRegisterResource(s->encoder, &reg));
    slot->texture = reg.registeredResource;

    NV_ENC_REGISTER_RESOURCE out = {0};
    out.version = NV_ENC_REGISTER_RESOURCE_VER;
    out.resourceType = NV_ENC_INPUT_RESOURCE_TYPE_DIRECTX;
    out.width = capacity;
    out.height = 1;
    out.resourceToRegister = buffer;
    out.bufferFormat = NV_ENC_BUFFER_FORMAT_U8;
    out.bufferUsage = NV_ENC_OUTPUT_BITSTREAM;
    CHECK("register bitstream output", s->api.nvEncRegisterResource(s->encoder, &out));
    slot->buffer = out.registeredResource;
    return 0;
}

int tb_nv_submit(Session *s, uint32_t i, uint64_t fence, uint64_t pts) {
    if (i >= s->count) return fail(s, "invalid submission index", -1);
    Surface *slot = &s->slots[i];
    NV_ENC_MAP_INPUT_RESOURCE in = {0}, out = {0};
    in.version = out.version = NV_ENC_MAP_INPUT_RESOURCE_VER;
    in.registeredResource = slot->texture;
    out.registeredResource = slot->buffer;
    CHECK("map NV12 input", s->api.nvEncMapInputResource(s->encoder, &in));
    slot->in.pInputBuffer = in.mappedResource;
    CHECK("map compressed output", s->api.nvEncMapInputResource(s->encoder, &out));
    slot->out.pOutputBuffer = out.mappedResource;
    slot->in.inputFencePoint.waitValue = fence;
    slot->out.outputFencePoint.signalValue = fence;
    NV_ENC_PIC_PARAMS pic = {0};
    pic.version = NV_ENC_PIC_PARAMS_VER;
    pic.inputWidth = s->width;
    pic.inputHeight = s->height;
    pic.inputTimeStamp = pts;
    pic.inputDuration = 1;
    pic.inputBuffer = &slot->in;
    pic.outputBitstream = &slot->out;
    pic.bufferFmt = NV_ENC_BUFFER_FORMAT_NV12;
    pic.pictureStruct = NV_ENC_PIC_STRUCT_FRAME;
    NVENCSTATUS status = s->api.nvEncEncodePicture(s->encoder, &pic);
    if (status == NV_ENC_ERR_NEED_MORE_INPUT) return 1;
    return status == NV_ENC_SUCCESS ? 0 : fail(s, "nvEncEncodePicture", status);
}

int tb_nv_eos(Session *s) {
    NV_ENC_PIC_PARAMS eos = {0};
    eos.version = NV_ENC_PIC_PARAMS_VER;
    eos.encodePicFlags = NV_ENC_PIC_FLAG_EOS;
    CHECK("NVENC EOS", s->api.nvEncEncodePicture(s->encoder, &eos));
    return 0;
}

int tb_nv_lock(Session *s, uint32_t i, const uint8_t **data, uint32_t *len,
               uint64_t *pts, uint32_t *key) {
    if (i >= s->count) return fail(s, "invalid lock index", -1);
    Surface *slot = &s->slots[i];
    NV_ENC_LOCK_BITSTREAM lock = {0};
    lock.version = NV_ENC_LOCK_BITSTREAM_VER;
    lock.outputBitstream = &slot->out;
    lock.doNotWait = 1;
    NVENCSTATUS status = s->api.nvEncLockBitstream(s->encoder, &lock);
    if (status == NV_ENC_ERR_LOCK_BUSY) return 1;
    if (status != NV_ENC_SUCCESS) return fail(s, "nvEncLockBitstream", status);
    slot->locked = 1;
    // hwEncodeStatus is a progress field (2 on completed frames here).
    // Only the API return value above is an NVENCSTATUS code.
    *data = lock.bitstreamBufferPtr;
    *len = lock.bitstreamSizeInBytes;
    *pts = lock.outputTimeStamp;
    *key = lock.pictureType == NV_ENC_PIC_TYPE_IDR;
    return 0;
}

int tb_nv_release(Session *s, uint32_t i) {
    if (i >= s->count) return fail(s, "invalid release index", -1);
    Surface *slot = &s->slots[i];
    if (slot->locked) {
        CHECK("unlock bitstream", s->api.nvEncUnlockBitstream(s->encoder, &slot->out));
        slot->locked = 0;
    }
    if (slot->in.pInputBuffer) {
        CHECK("unmap input", s->api.nvEncUnmapInputResource(s->encoder, slot->in.pInputBuffer));
        slot->in.pInputBuffer = NULL;
    }
    if (slot->out.pOutputBuffer) {
        CHECK("unmap output", s->api.nvEncUnmapInputResource(s->encoder, slot->out.pOutputBuffer));
        slot->out.pOutputBuffer = NULL;
    }
    return 0;
}

// A lost device or permanently stalled fence cannot safely be individually
// unmapped. End ownership with the driver while all COM references are alive.
void tb_nv_abort(Session *s) {
    if (s->encoder) {
        s->api.nvEncDestroyEncoder(s->encoder);
        s->encoder = NULL;
    }
}

void tb_nv_close(Session *s) {
    if (s->encoder) {
        for (uint32_t i = 0; i < s->count; ++i) {
            Surface *slot = &s->slots[i];
            tb_nv_release(s, i);
            if (slot->texture) s->api.nvEncUnregisterResource(s->encoder, slot->texture);
            if (slot->buffer) s->api.nvEncUnregisterResource(s->encoder, slot->buffer);
        }
        s->api.nvEncDestroyEncoder(s->encoder);
    }
    if (s->dll) FreeLibrary(s->dll);
    free(s);
}
