"""The GPU effect route asks FFmpeg for the NVIDIA card's Vulkan device, and says so when there is none."""
from contextlib import contextmanager
from fractions import Fraction
from types import SimpleNamespace

import pytest

from twobyteasr.exports import gpu_vulkan_device as device

# What FFmpeg printed on a Hyper-V guest that shares an RTX 5070 Ti: the NVIDIA driver offers no Vulkan device.
GUEST = """[Vulkan @ 000001] Supported layers:
[Vulkan @ 000001] \tVK_LAYER_NV_optimus
[Vulkan @ 000001] GPU listing:
[Vulkan @ 000001]     0: AMD Radeon(TM) Graphics (integrated) (0x164e)
[Vulkan @ 000001]     1: AMD Radeon(TM) Graphics (integrated) (0x164e)
[Vulkan @ 000001] Device 0 selected: AMD Radeon(TM) Graphics (integrated) (0x164e)
[Vulkan @ 000001]     0: graphics compute transfer sparse (queues: 1)
[Vulkan @ 000001]     1: compute transfer sparse (queues: 2)
"""
LAPTOP = """[Vulkan @ 0a] GPU listing:
[Vulkan @ 0a]     0: Intel(R) UHD Graphics 770 (integrated) (0xa780)
[Vulkan @ 0a]     1: NVIDIA GeForce RTX 5070 Ti (discrete) (0x2c05)
[Vulkan @ 0a] Device 0 selected: Intel(R) UHD Graphics 770 (integrated) (0xa780)
"""
DESKTOP = """[Vulkan @ 0b] GPU listing:
[Vulkan @ 0b]     0: NVIDIA GeForce RTX 5070 Ti (discrete) (0x2c05)
[Vulkan @ 0b] Device 0 selected: NVIDIA GeForce RTX 5070 Ti (discrete) (0x2c05)
[Vulkan @ 0b]     0: graphics compute transfer sparse (queues: 16)
"""


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(device, '_PROBED', {})
    binary = tmp_path / 'ffmpeg.exe'
    binary.write_bytes(b'')
    return binary


def test_listing_names_devices_by_number_and_ignores_the_queue_rows():
    assert device.parse_listing(GUEST) == ['AMD Radeon(TM) Graphics', 'AMD Radeon(TM) Graphics']
    assert device.parse_listing(LAPTOP) == ['Intel(R) UHD Graphics 770', 'NVIDIA GeForce RTX 5070 Ti']
    assert device.parse_listing(DESKTOP) == ['NVIDIA GeForce RTX 5070 Ti']
    assert device.parse_listing('Device creation failed: -19.') == []


def test_the_nvidia_card_is_chosen_wherever_it_is_listed():
    assert device.nvidia_index(device.parse_listing(LAPTOP)) == 1
    assert device.nvidia_index(device.parse_listing(DESKTOP)) == 0
    assert device.nvidia_index(device.parse_listing(GUEST)) is None
    assert device.nvidia_index(['Quadro P2000']) == 0 and device.nvidia_index(['Intel(R) Arc(TM) A770']) is None


def test_an_all_nvidia_computer_keeps_device_zero_without_the_listing(monkeypatch, fresh):
    monkeypatch.setattr(device, 'only_nvidia_adapters', lambda: True)
    monkeypatch.setattr(device, 'listed_devices', lambda ffmpeg: pytest.fail('listing was read'))
    assert device.vulkan_index(fresh) == 0
    assert device.missing_reason(fresh) == ''


def test_another_adapter_means_the_listing_is_read_once(monkeypatch, fresh):
    calls = []
    monkeypatch.setattr(device, 'only_nvidia_adapters', lambda: False)
    monkeypatch.setattr(device, 'listed_devices', lambda ffmpeg: calls.append(1) or device.parse_listing(LAPTOP))
    assert device.vulkan_index(fresh) == 1 and device.vulkan_index(fresh) == 1
    assert len(calls) == 1 and device.missing_reason(fresh) == ''


def test_no_nvidia_vulkan_device_gives_a_reason_in_plain_words(monkeypatch, fresh):
    monkeypatch.setattr(device, 'only_nvidia_adapters', lambda: False)
    monkeypatch.setattr(device, 'listed_devices', lambda ffmpeg: device.parse_listing(GUEST))
    assert device.vulkan_index(fresh) is None
    assert 'NVIDIA' in device.missing_reason(fresh) and 'CPU' in device.missing_reason(fresh)
    monkeypatch.setattr(device, '_PROBED', {})
    monkeypatch.setattr(device, 'listed_devices', lambda ffmpeg: [])
    assert device.vulkan_index(fresh) is None and 'Vulkan' in device.missing_reason(fresh)


def test_a_failed_start_on_device_zero_earns_one_retry_on_the_listed_card(monkeypatch, fresh):
    monkeypatch.setattr(device, 'only_nvidia_adapters', lambda: True)
    monkeypatch.setattr(device, 'listed_devices', lambda ffmpeg: device.parse_listing(LAPTOP))
    assert device.vulkan_index(fresh) == 0
    assert device.relearn(fresh, 0) is True
    assert device.vulkan_index(fresh) == 1
    assert device.relearn(fresh, 1) is False          # the listing is already known: no second retry


def test_a_failed_start_on_the_right_device_is_not_retried(monkeypatch, fresh):
    monkeypatch.setattr(device, 'only_nvidia_adapters', lambda: True)
    monkeypatch.setattr(device, 'listed_devices', lambda ffmpeg: device.parse_listing(DESKTOP))
    assert device.relearn(fresh, 0) is False


def test_failure_notice_keeps_the_first_line_without_ffmpeg_prefixes():
    text = device.failure_notice('[CUDA @ 000001b5] [error] Could not derive CUDA device.\nFFmpeg 退出码：1')
    assert text.endswith('原因：Could not derive CUDA device.') and 'CPU' in text


def test_shared_command_reuses_the_windows_vulkan_device():
    from twobyteasr.exports.gpu_parallel_command import shared_effect_command

    def part(name):
        return ['ffmpeg', '-y', '-init_hw_device', 'vulkan=fx:1,disable_multiplane=1', '-filter_hw_device', 'fx',
                '-hwaccel', 'vulkan', '-hwaccel_device', 'fx', '-hwaccel_output_format', 'vulkan', '-i', 'clip',
                '-filter_complex', '[0:v:0]null[fxvideo]', '-map', '[fxvideo]', '-an', '-frames:v', '9',
                '-c:v', 'h264_nvenc', '-progress', 'pipe:1', '-nostats', name]
    command = shared_effect_command([part('a.mp4'), part('b.mp4')])
    assert command[command.index('-init_hw_device') + 1] == 'vulkan=fx:1,disable_multiplane=1'
    assert command.count('-init_hw_device') == 1


@pytest.mark.parametrize('index', [0, 1])
def test_effect_window_names_the_chosen_vulkan_device(monkeypatch, tmp_path, index):
    from twobyteasr.exports import gpu_effect_shader, gpu_shader_cache
    from twobyteasr.exports.gpu_window_command import compile_effect_window
    monkeypatch.setattr(gpu_effect_shader, 'shader', lambda *a, **k: None)
    monkeypatch.setattr(gpu_shader_cache, 'private_prefix', lambda *a: '')
    spec = dict(offset=Fraction(0), origin=Fraction(0), runs=[(0, 30, True)], decode_path='clip.mp4', width=1920, height=1080,
                color_signature=(1, 1, 1, 1), chroma_location='left', folder=str(tmp_path), cancel_check=None)
    if index:
        spec['vulkan_index'] = index
    job = SimpleNamespace(ass_path='', preview_url='', settings=SimpleNamespace(audio_codec='none'))
    command = compile_effect_window('ffmpeg', job, {}, spec, 'null', Fraction(0), Fraction(60), 30)
    assert command[command.index('-init_hw_device') + 1] == f'vulkan=fx:{index},disable_multiplane=1'


def test_cpu_fallback_tells_the_export_page_why(monkeypatch, tmp_path):
    """No Vulkan device for the NVIDIA card: the job goes to the CPU compositor and the page gets one notice."""
    from twobyteasr.exports import effect_stream, gpu_flv_index, native_frame_windows, studio_render, timeline_media
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings

    class Reached(Exception):
        pass

    def no_gpu(job, graph, ffmpeg):
        job.export_context['gpu_effects_notice'] = '这台电脑的 NVIDIA 显卡没有提供 Vulkan 设备，改用 CPU 逐帧合成。'
        return None

    @contextmanager
    def stop(*args, **kwargs):
        raise Reached
        yield

    monkeypatch.setattr(native_frame_windows, 'candidate', no_gpu)
    monkeypatch.setattr(gpu_flv_index, 'sources_to_index', lambda job, graph: [])
    monkeypatch.setattr(timeline_media, 'export_range_graph', lambda graph, start, duration: graph)
    monkeypatch.setattr(effect_stream, 'has_video_effects', lambda graph: True)
    monkeypatch.setattr(effect_stream, 'prepared_effect_job', stop)
    job = RenderJob('clip.mp4', '', str(tmp_path / 'out.mp4'), RenderSettings(encoder='h264_nvenc', fps=60),
                    video_graph=dict(video_tracks=[]), start_seconds=0, duration_seconds=1)
    heard = []
    with pytest.raises(Reached):
        studio_render.run_render_job('ffmpeg', job, progress=heard.append)
    assert heard == [{'notice': '这台电脑的 NVIDIA 显卡没有提供 Vulkan 设备，改用 CPU 逐帧合成。', 'fallback': '1'}]
    assert 'gpu_effects_notice' not in job.export_context
