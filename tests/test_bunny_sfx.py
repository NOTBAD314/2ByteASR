"""兔白's sound effects (2026-11-27): every sound is made, quiet enough, rate-limited and muted with her voice.

2026-12-11: three sound styles, several versions of the common reactions, and the purr that goes on
breath by breath while she is petted and fades out after."""
import json

import numpy as np
import pytest

from twobyteasr.app import bunny_sfx
from twobyteasr.app import bunny_sound_recipes as recipes
from twobyteasr.app.bunny_sfx import MOVE_SOUNDS, NAMES, BunnySfx, Purr, sound_pcm


class _Voice:
    def __init__(self, enabled=True):
        self.enabled = enabled
        self.pushed = []

    def play_pcm(self, pcm):
        self.pushed.append(pcm)
        return True


class _EffectVoice:
    """Like MascotVoice: effects are made in her audio process, a channel can be faded."""

    def __init__(self, enabled=True):
        self.enabled = enabled
        self.effects = []
        self.fades = []

    def play_effect(self, name, variant, pitch, volume, style='bunny', channel=''):
        self.effects.append((name, variant, pitch, volume, style, channel))
        return True

    def fade_channel(self, channel, seconds):
        self.fades.append((channel, seconds))
        return True


def _samples(pcm):
    return np.frombuffer(pcm, '<i2').astype(np.float64) / 32767


def test_bundled_samples_match_authored_pcm_and_custom_pitch():
    from zipfile import ZipFile
    with ZipFile(bunny_sfx._bank_path()) as bank:
        keys = bank.namelist()
        for key in keys:
            style, name, options = key.split('/')
            variant, pitch = map(int, options.split('-'))
            assert recipes.own(name, style), key                       # borrowed sounds are not stored twice
            mono = bank.read(key)
            assert mono == np.frombuffer(bunny_sfx._synthesize(name, variant, pitch / 1000, style), '<i2')[0::2].tobytes(), key
    stored = {tuple(key.split('/')[:2]) for key in keys}
    assert stored == {(style, name) for style in recipes.STYLES for name in NAMES if recipes.own(name, style)}
    assert sound_pcm('knock', 3, 1.0087) == bunny_sfx._synthesize('knock', 3, 1.0087)


@pytest.mark.parametrize('style', recipes.STYLES)
def test_every_sound_is_short_stereo_pcm_below_full_scale(style):
    for name in NAMES:
        for variant in range(bunny_sfx.VARIANTS):
            pcm = sound_pcm(name, variant, 1.0, style)
            assert pcm and len(pcm) % 4 == 0, (style, name)
            samples = _samples(pcm)
            assert np.array_equal(samples[0::2], samples[1::2]), (style, name)          # the same on both sides
            seconds = len(samples) / 2 / bunny_sfx.RATE
            longest = 2.1 if name in recipes.PURRS or name == 'snore' else 0.9          # these are one breath
            assert 0.02 < seconds <= longest, (style, name, seconds)
            assert np.max(np.abs(samples)) <= 0.71, (style, name)                      # never louder than -3 dB
            assert np.sqrt(np.mean(samples ** 2)) < 0.075, (style, name)               # quieter than her voice


def test_borrowed_sounds_are_the_bunnys_and_the_quiet_style_is_quieter():
    assert sound_pcm('hop', 1, 1.0, 'cat') == sound_pcm('hop', 1, 1.0, 'bunny')
    assert sound_pcm('pat', 0, 1.0, 'cat') != sound_pcm('pat', 0, 1.0, 'bunny')       # a mew, not her 「mi」
    for name in ('hop', 'pat', 'grab', 'purr'):
        loud = np.sqrt(np.mean(_samples(sound_pcm(name, 0, 1.0, 'bunny')) ** 2))
        quiet = np.sqrt(np.mean(_samples(sound_pcm(name, 0, 1.0, 'quiet')) ** 2))
        assert quiet < loud * 0.75, name


def test_the_common_reactions_come_in_several_versions():
    for style in recipes.STYLES:
        for name in ('pat', 'grab', 'cheer', 'giggle', 'hmph', 'land'):
            made = {sound_pcm(name, variant, 1.0, style) for variant in range(bunny_sfx.VARIANTS)}
            assert recipes.versions(name, style) >= 2, (style, name)
            assert len(made) >= 2, (style, name)


def test_a_giggle_is_one_to_three_hee_not_always_the_triplet():
    lengths = {round(len(sound_pcm('giggle', variant)) / 4 / bunny_sfx.RATE, 2) for variant in range(3)}
    assert len(lengths) == 3                                                  # 1, 2 and 3 「嘻」
    assert min(lengths) < 0.1


def test_breath_lengths_match_the_sounds():
    for style in recipes.STYLES:
        for name in recipes.PURRS:
            for variant in range(bunny_sfx.VARIANTS):
                frames = len(sound_pcm(name, variant, 1.0, style)) // 4
                assert frames == round(recipes.breath_seconds(name, style, variant) * bunny_sfx.RATE), (style, name, variant)


def _rolls_a_second(samples):
    """How often the loudness swells and falls (its spectrum's centre, 3-35 a second)."""
    envelope = np.convolve(np.abs(samples), np.ones(480) / 480, mode='same')[::48]
    envelope -= envelope.mean()
    power = np.abs(np.fft.rfft(envelope * np.hanning(len(envelope)))) ** 2
    freqs = np.fft.rfftfreq(len(envelope), 0.001)
    band = (freqs > 3) & (freqs < 35)
    return float((freqs[band] * power[band]).sum() / power[band].sum())


def _strongest(samples):
    spectrum = np.convolve(np.abs(np.fft.rfft(samples)) ** 2, np.ones(9), mode='same')
    return float(np.fft.rfftfreq(len(samples), 1 / bunny_sfx.RATE)[np.argmax(spectrum)])


def _tone_share(samples):
    """How much of a sound is tones (1) rather than noise or a rattle (0): each 30 ms against itself one
    period of 250-1200 Hz later, the median over its loud parts."""
    size, lags = 1440, range(bunny_sfx.RATE // 1200, bunny_sfx.RATE // 250)
    floor, shares = 0.3 * np.sqrt(np.mean(samples ** 2)), []
    for at in range(0, len(samples) - size - max(lags), size):
        one = samples[at:at + size]
        if np.sqrt(np.mean(one ** 2)) < floor:
            continue
        shares.append(max(float(np.dot(one, other) / (np.linalg.norm(one) * np.linalg.norm(other) + 1e-12))
                          for other in (samples[at + lag:at + lag + size] for lag in lags)))
    return float(np.median(shares))


@pytest.mark.parametrize('style', recipes.STYLES)
def test_a_purr_is_a_few_slow_round_rolls(style):
    """2026-12-11, the user on the tries before this one: 25 pulses a second, an engine; a fast flutter on
    a held tone, a mosquito (8-23 a second, at 270 as at 530 Hz). Picked: about 6 rolls a second, 360 Hz."""
    for name in (*recipes.PURRS, 'snore'):
        breaths = [_samples(sound_pcm(name, variant, 1.0, style))[0::2] for variant in range(bunny_sfx.VARIANTS)]
        if style != 'quiet':                             # (bare air flickers by itself, which would count as rolls)
            assert 4 < _rolls_a_second(np.concatenate(breaths)) < 7.5, (style, name)
        for variant, samples in enumerate(breaths):
            if style == 'quiet':
                assert _tone_share(samples) < 0.6, (name, variant)                  # air alone: no voice
            else:
                assert _tone_share(samples) > 0.85, (style, name, variant)
                assert 290 < _strongest(samples) < 400, (style, name, variant)


def test_between_two_rolls_the_sound_nearly_closes():
    """Nothing in a breath holds one thin tone: within its louder half it drops off again and again."""
    for variant in range(bunny_sfx.VARIANTS):
        samples = _samples(sound_pcm('purr', variant))[0::2]
        envelope = np.convolve(np.abs(samples), np.ones(480) / 480, mode='same')[:int(0.6 * bunny_sfx.RATE)]
        inside = envelope[int(0.1 * bunny_sfx.RATE):]
        low = inside < 0.35 * envelope.max()
        assert np.count_nonzero(np.diff(low.astype(int)) == 1) >= 2, variant


def test_walking_and_handling_buttons_is_5_db_quieter_than_her_other_sounds():
    def level(name):
        return 20 * np.log10(np.sqrt(np.mean(_samples(sound_pcm(name, 0)) ** 2)))
    for name in ('land', 'plop', 'leap', 'knock', 'clank', 'tap', 'pop'):      # as loud as a bonk before
        assert level(name) == pytest.approx(level('bonk') - 5, abs=0.1), name
    assert level('hop') == pytest.approx(level('swat') - 5, abs=0.1)
    # sounds other things share are turned down where she handles a button or card, once
    voice = _EffectVoice()
    sfx = BunnySfx(voice, warm=False)
    assert sfx.move('tumble') and sfx.move('push') and sfx.move('beam')
    assert [(effect[0], round(20 * np.log10(effect[3]), 2)) for effect in voice.effects] == [
        ('bonk', -5.0), ('tap', 0.0), ('sparkle', 0.0)]
    assert bunny_sfx.part_volume('sparkle') == pytest.approx(10 ** (-5 / 20)) and bunny_sfx.part_volume('pop') == 1.0


def test_moves_only_name_existing_sounds():
    assert set(MOVE_SOUNDS.values()) <= set(NAMES)
    assert 'belly_up' not in MOVE_SOUNDS          # rolling on her back no longer starts with a giggle


def test_play_respects_mute_rate_limit_and_unknown_names():
    voice = _Voice()
    sfx = BunnySfx(voice, warm=False)
    sfx.fixed_style = 'bunny'
    assert sfx.play('hop')
    assert not sfx.play('hop')                       # too soon after the last hop
    assert sfx.play('clank')
    assert not sfx.play('no-such-sound')
    assert len(voice.pushed) == 2
    assert sfx.move('cheer') and not sfx.move('tilt')     # a move with a sound, one without
    muted = _Voice(enabled=False)
    assert not BunnySfx(muted, warm=False).play('grab') and muted.pushed == []


def test_effects_go_out_in_the_chosen_style(monkeypatch):
    from twobyteasr.app import bunny_permissions
    voice = _EffectVoice()
    sfx = BunnySfx(voice, warm=False)
    monkeypatch.setattr(bunny_permissions, '_sound_style', 'cat')
    assert sfx.play('pat', variant=2)
    assert voice.effects[-1] == ('pat', 2, 1.0, 1.0, 'cat', '')
    monkeypatch.setattr(bunny_permissions, '_sound_style', 'nonsense')
    assert sfx.play('grab')
    assert voice.effects[-1][4] == 'bunny'


def test_the_sound_style_is_stored_with_her_settings(monkeypatch):
    from twobyteasr.app import bunny_permissions, onboarding
    state = {}
    monkeypatch.setattr(onboarding, 'load_state', lambda: dict(state))
    monkeypatch.setattr(onboarding, 'save_state', lambda value: state.update(value))
    monkeypatch.setattr(bunny_permissions, '_sound_style', None)
    assert bunny_permissions.load()['sound_style'] == 'bunny'                 # settings from before: the default
    assert bunny_permissions.current_sound_style() == 'bunny'
    bunny_permissions.save({'sound_style': 'quiet'})
    assert bunny_permissions.current_sound_style() == 'quiet'
    assert state['bunny_permissions']['sound_style'] == 'quiet'
    bunny_permissions.save({'sound_style': 'loud'})                          # not a style: unchanged
    assert bunny_permissions.load()['sound_style'] == 'quiet'


def test_volume_scales_the_samples():
    voice = _Voice()
    sfx = BunnySfx(voice, warm=False)
    sfx.fixed_style = 'bunny'
    sfx.play('bonk', volume=0.5)
    quiet = np.abs(np.frombuffer(voice.pushed[0], '<i2')).max()
    loudest = max(np.abs(np.frombuffer(sound_pcm('bonk', variant), '<i2')).max() for variant in range(4))
    assert quiet <= loudest * 0.5 + 2


def test_play_helper_never_raises_without_sfx():
    assert bunny_sfx.play(object(), 'hop') is False
    assert bunny_sfx.purr(object()) is False
    bunny_sfx.stop_purr(object())

    class Broken:
        class sfx:  # noqa: N801 - a stand-in
            @staticmethod
            def play(*_args, **_kwargs):
                raise RuntimeError('boom')
    assert bunny_sfx.play(Broken(), 'hop') is False


# ---------------------------------------------------------------- the purr
class _Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def _purr(style='cat'):
    voice = _EffectVoice()
    sfx = BunnySfx(voice, warm=False)
    sfx.fixed_style = style
    clock = _Clock()
    sfx.purr = Purr(sfx, clock=clock)
    return sfx.purr, voice, clock


def _pet(purr, clock, seconds, step=0.05, strength=1.0):
    end = clock.now + seconds
    while clock.now < end:
        purr.keep(strength)
        clock.now += step


def test_petting_purrs_breath_after_breath_on_its_own_channel():
    purr, voice, clock = _purr()
    _pet(purr, clock, 3.0)
    names = [effect[0] for effect in voice.effects]
    assert names and set(names) == {'purr'}
    assert all(effect[5] == bunny_sfx.PURR_CHANNEL for effect in voice.effects)
    assert 2 <= len(names) <= 3                       # a breath is about 1.4 s: no machine-gun repeats
    assert voice.fades == []


def test_the_purr_deepens_then_gets_sleepy():
    purr, voice, clock = _purr()
    _pet(purr, clock, 12.0)
    names = [effect[0] for effect in voice.effects]
    assert names[0] == 'purr' and 'purr_deep' in names and names[-1] == 'purr_sleepy'
    breaths = [effect[:2] for effect in voice.effects]
    assert all(one != two for one, two in zip(breaths, breaths[1:])), 'the same breath twice running'


def test_stroking_faster_purrs_louder():
    purr, voice, clock = _purr()
    _pet(purr, clock, 1.0, strength=0.4)
    assert voice.effects[0][3] == pytest.approx(0.4)
    purr.stop()
    clock.now += 1
    _pet(purr, clock, 0.2, strength=1.0)
    assert voice.effects[-1][3] == pytest.approx(1.0)


def test_letting_go_fades_the_purr_within_half_a_second():
    purr, voice, clock = _purr()
    _pet(purr, clock, 1.5)
    clock.now += Purr.KEEP_S + 0.01
    purr.tick()
    assert voice.fades == [(bunny_sfx.PURR_CHANNEL, Purr.FADE_S)] and Purr.FADE_S <= 0.5
    assert not purr.active
    sent = len(voice.effects)
    clock.now += 2
    purr.tick()
    assert len(voice.effects) == sent


def test_a_short_pause_between_strokes_keeps_the_purr_where_it_was():
    purr, voice, clock = _purr()
    _pet(purr, clock, 5.0)
    assert purr.kind() == 'purr_deep'
    clock.now += Purr.KEEP_S + 0.01
    purr.tick()                                     # faded
    clock.now += 0.6
    _pet(purr, clock, 0.2)
    assert voice.effects[-1][0] == 'purr_deep', 'picked up where it was'
    purr.stop()
    clock.now += Purr.RESUME_S + 1
    _pet(purr, clock, 0.2)
    assert voice.effects[-1][0] == 'purr', 'after a real break it starts soft again'


def test_a_muted_voice_never_purrs():
    purr, voice, clock = _purr()
    voice.enabled = False
    assert not purr.keep()
    assert voice.effects == [] and not purr.active


# ---------------------------------------------------------------- her audio stream
@pytest.fixture
def stream():
    from PySide6.QtCore import QCoreApplication
    from twobyteasr.app.tour_mascot import _BabbleStream
    QCoreApplication.instance() or QCoreApplication([])
    return _BabbleStream()


def _pcm(value, frames):
    return np.full(frames * 2, value, '<i2').tobytes()


def test_a_channel_mixes_with_the_other_sounds_and_fades_alone(stream):
    stream.push(_pcm(1000, 4800))
    stream.push(_pcm(2000, 48000), 'purr')
    first = np.frombuffer(stream.readData(400), '<i2')
    assert first[0] == 3000                              # both at once
    stream.fade('purr', 0.1)
    left = np.frombuffer(stream.readData(4 * 9600), '<i2')
    assert left[2 * 2400] < 3000 and left[2 * 4800] == 0      # fading, and gone within 0.1 s
    stream.push(_pcm(500, 10))
    assert np.frombuffer(stream.readData(40), '<i2')[0] == 500


def test_fading_every_channel_and_reading_silence(stream):
    assert stream.readData(16) == bytes(16)
    stream.push(_pcm(800, 480), 'purr')
    stream.push(_pcm(800, 480), 'other')
    stream.fade('*', 0.001)
    data = np.frombuffer(stream.readData(4 * 480), '<i2')
    assert np.count_nonzero(data) <= 2 * 48                  # 1 ms = 48 frames, then silence


def test_the_audio_process_takes_style_channel_and_fade_packets(monkeypatch):
    """The packets MascotVoice sends (E with style and channel, F to fade) parse as the process reads them."""
    from twobyteasr.app.tour_mascot import MascotVoice
    sent = []

    class Audio:
        def send(self, packet, start=True):
            sent.append((packet, start))
            return True
    voice = MascotVoice.__new__(MascotVoice)
    voice.enabled, voice._audio = True, Audio()
    assert voice.play_effect('purr', 1, 1.0, 0.7, 'cat', 'purr')
    assert voice.fade_channel('purr', 0.5)
    effect, fade = sent
    assert effect[0][:1] == b'E' and json.loads(effect[0][1:]) == ['purr', 1, 1.0, 0.7, 'cat', 'purr'] and effect[1]
    assert fade[0][:1] == b'F' and json.loads(fade[0][1:]) == ['purr', 0.5] and fade[1] is False   # never starts it
