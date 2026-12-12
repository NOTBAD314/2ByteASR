"""Looks the Looks studio makes: pinned tools and a tool's preview; plain values, no window."""
from twobyteasr.playback import looks_catalog, looks_engine as looks
from twobyteasr.playback import looks_variations as variations


def test_pinned_tools_stay_when_another_look_is_chosen():
    mine = looks.look_spec(dict(preset='teal-orange', tools=dict(grade=dict(grade=dict(temperature=.4)), grain=dict(amount=.7))))
    chosen = looks_catalog.spec_of('noir')
    kept = variations.pinned_into(chosen, mine, {'grade'})
    assert kept['tools']['grade'] == mine['tools']['grade'] and kept['tools']['grain'] == chosen['tools']['grain']
    assert kept['preset'] == 'noir' and set(kept['tools']) == set(chosen['tools']) | {'grade'}
    assert list(kept['tools']) == [name for name in looks.TOOLS if name in kept['tools']], 'the chain keeps its order'
    cleared = variations.pinned_into(None, mine, {'grade', 'vignette'})
    assert cleared['tools'] == {'grade': mine['tools']['grade']} and 'preset' not in cleared
    assert variations.pinned_into(None, mine, set()) is None
    assert variations.pinned_into(chosen, mine, set()) == chosen


def test_a_tool_is_previewed_as_it_will_be_added_and_one_in_the_look_keeps_its_values():
    mine = looks.look_spec(dict(tools=dict(vignette=dict(amount=.9, on=False))))
    assert variations.with_tool(mine, 'vignette')['tools']['vignette'] == {'amount': .9}, 'switched on to be seen'
    added = variations.with_tool(mine, 'bloom')
    assert added['tools']['bloom'] == {} and added['tools']['vignette'] == {'on': False, 'amount': .9}
    assert list(added['tools']) == ['bloom', 'vignette'], 'the chain keeps its order'
    assert variations.with_tool(None, 'grain')['tools'] == {'grain': {}}
