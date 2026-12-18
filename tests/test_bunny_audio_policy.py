"""Audibility belongs to the bunny only. No system or project mixer changes."""
import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication
from twobyteasr.app import onboarding
from twobyteasr.app.tour_mascot import MascotVoice, _BabbleStream
from twobyteasr.app.bunny_sfx import BunnySfx


@pytest.fixture
def state(monkeypatch):
    store = dict(mascot_voice=False, seen=['intro'])
    monkeypatch.setattr(onboarding,'load_state',lambda:dict(store))
    monkeypatch.setattr(onboarding,'save_state',lambda data:store.update(data))
    return store


def test_legacy_and_independent_settings(state):
    from twobyteasr.app import bunny_audio_policy as audio
    assert audio.load() == dict(mute_effects=True,mute_voice=True,effects_volume=100,voice_volume=100)
    audio.save(dict(mute_effects=False,effects_volume=101,voice_volume=-4))
    assert audio.load() == dict(mute_effects=False,mute_voice=True,effects_volume=100,voice_volume=0)
    assert state['seen']==['intro'] and state['mascot_voice'] is True
    audio.save(dict(voice_volume=45,effects_volume='bad'))
    assert audio.load()['effects_volume']==100
    voice=MascotVoice()
    voice.set_enabled(False)
    assert audio.load()['mute_effects'] and audio.load()['mute_voice']
    voice.set_enabled(True)
    assert not audio.load()['mute_effects'] and audio.load()['mute_voice']
    assert audio.load()['voice_volume']==45


def test_live_mute_splits_purr_speech_and_pcm(state,monkeypatch):
    from twobyteasr.app import bunny_audio_policy as audio
    app=QCoreApplication.instance() or QCoreApplication([])
    a,b=MascotVoice(),MascotVoice()
    packets=[]
    for voice in a,b:
        monkeypatch.setattr(voice._audio,'send',lambda packet,start=True:packets.append(packet) or True)
    sfx=BunnySfx(a,warm=False)
    sfx.fixed_style='bunny'
    monkeypatch.setattr(sfx.purr,'_run_timer',lambda:None)
    audio.save(dict(mute_effects=False,effects_volume=25))
    assert a.enabled and b.enabled
    packets.clear()
    assert sfx.purr.keep() and a.play_pcm(b'1234') and b.say('我')
    assert [p[:1] for p in packets]==[b'E',b'P']
    audio.save(dict(mute_effects=True,mute_voice=False,voice_volume=40))
    assert not sfx.purr.keep() and not sfx.play('pat') and not b.play_pcm(b'1234')
    packets.clear()
    assert a.say('她')
    assert [p[:1] for p in packets]==[b'V']
    audio.save(dict(voice_volume=0))
    assert not b.voice_audible


def test_real_stream_scales_both_groups_and_fades_independently():
    stream=_BabbleStream()
    pcm=np.full(2*48000,2000,'<i2').tobytes()
    stream.set_levels(25,50)
    stream.push(pcm)
    stream.push(pcm,'purr')
    stream.push(pcm,'voice')
    def sample():
        return np.frombuffer(stream.readData(4),'<i2')[0]
    assert sample()==2000
    stream.set_levels(0,50)
    assert sample()==2000
    stream.readData(4*4800)
    assert sample()==1000
    stream.set_levels(100,25)
    assert sample()==500
    stream.push(pcm,'purr')
    stream.set_levels(100,0)
    stream.readData(4*4800)
    assert sample()==2000
    stream.fade('*',.01)
    stream.readData(4*960)
    assert sample()==0



def test_muting_a_purr_already_fading_does_not_leave_half_a_second_of_sound():
    stream=_BabbleStream()
    stream.push(np.full(2*48000,1000,'<i2').tobytes(),'purr')
    stream.fade('purr',.5)
    stream.set_levels(0,100)
    stream.readData(4*4800)
    assert stream.readData(4)==bytes(4)


def test_new_voice_loads_last_mix_before_first_sound(state):
    from twobyteasr.app import bunny_audio_policy as audio
    audio.save(dict(mute_voice=True,mute_effects=False,voice_volume=65,effects_volume=29))
    voice=MascotVoice()
    assert not voice.voice_audible and voice.effects_audible
    assert voice._audio._levels==(29,0)
