"""Collaboration boundaries, real W14 containers, content links and three-way edits."""
from copy import deepcopy
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from twobyteasr.projects import portable_bundle as portable
from twobyteasr.projects import team_handoff as team
from twobyteasr.projects.semantic_merge import Manual, payload, three_way_merge
from twobyteasr.projects.studio_project import StudioCue, SubtitleProject, load_project, save_project
from twobyteasr.subtitle_rules import subtitle_translation as tr
from tests.w18_handoff_sample import check_result, decisions, exchange, sample


def _base(tmp_path):
    movie = tmp_path / '渡口.mp4'
    movie.write_bytes(b'picture' * 123456)
    return sample(movie, 8)


def _three(tmp_path):
    p = _base(tmp_path)
    return tuple(SubtitleProject.from_dict(payload(p)) for _ in range(3))


def test_two_editors_200_dual_rows_5_conflicts_and_one_cut(tmp_path):
    path, ours, returned, issued = exchange(tmp_path)
    old = payload(ours)
    info = team.unpack_handoff(returned, tmp_path / '返稿', current=ours, available_fonts=())
    assert info.member == '阿明' and info.origin_member == '小岚'
    assert info.base_revision == team.verify_handoff(issued).base_revision
    assert info.assignments == (team.Assignment('阿明', 2000, 245000, ('人名', '末班车'), '校对原文和英文译文'),)
    assert returned.stat().st_size < 180000
    assert info.manifest['external'] and '识别证据' in sum(info.manifest['roles'].values(), [])
    plan = team.merge_handoff(ours, info, project_path=path)
    choices = decisions(plan.conflicts)
    for i, conflict in enumerate(plan.conflicts):
        assert conflict.start_ms == 2200 + 1200 * i and conflict.end_ms == 3200 + 1200 * i
        assert conflict.base_at and conflict.ours_at and conflict.theirs_at
        assert conflict.source_path == ours.media.path
    with pytest.raises(ValueError, match='未裁决'):
        plan.resolve({})
    result = plan.resolve(choices)
    check_result(result)
    assert payload(ours) == old
    assert result.project_id == ours.project_id
    assert result.asr_evidence == ours.asr_evidence
    check_result(load_project(save_project(result, tmp_path / '合并.2byteproj')))
    check_result(plan.resolve(choices))
    ours.cues[-1].text = '比较期间又改过'
    with pytest.raises(ValueError, match='变化'):
        plan.check_current(ours)


def test_same_cue_distinct_fields_reorder_nested_styles_and_inserts(tmp_path):
    b, o, t = _three(tmp_path)
    o.cues[1].appearance_override = {'translation': {'style': {'bold': True}}}
    t.cues[1].appearance_override = {'translation': {'style': {'italic': True}}}
    t.cues[1].text = '另一个字段'
    o.styles[0].bold = True
    t.styles[0].italic = True
    o.speakers[0].color = '#123445'
    t.speakers[0].name = '新名字'
    t.video_tracks[0].enabled = False
    o.video_tracks[0].name = '重命名'
    o.cues.reverse()
    t.cues.insert(1, StudioCue('new', 81, 111, '插入'))
    o.cues.insert(2, StudioCue('also-new', 131, 152, '另一句'))
    m = three_way_merge(b, o, t).resolve()
    assert len(m.cues) == 10 and m.cues[0].id == 'cue-7'
    row = next(c for c in m.cues if c.id == 'cue-1')
    assert row.text == '另一个字段'
    assert row.appearance_override['translation']['style'] == {'bold': True, 'italic': True}
    assert m.styles[0].bold and m.styles[0].italic
    assert m.speakers[0].name == '新名字' and m.speakers[0].color == '#123445'
    assert m.video_tracks[0].name == '重命名' and not m.video_tracks[0].enabled


def test_clear_and_review_are_one_choice_including_provenance(tmp_path):
    b = _base(tmp_path)
    tr.set_manual(b, 'cue-1', 'first')
    o, t = (SubtitleProject.from_dict(payload(b)) for _ in range(2))
    tr.set_manual(o, 'cue-1', '')
    tr.set_manual(t, 'cue-1', 'second')
    o.cues[1].text = '本地校完'
    plan = three_way_merge(b, o, t)
    conflict, = plan.conflicts
    assert (conflict.base, conflict.ours, conflict.theirs) == ('first', '', 'second')
    assert conflict.field == 'translation'
    kept = plan.resolve({conflict.key: 'ours'})
    assert tr.records_of(kept)['cue-1']['cleared']
    assert 'cue-1' not in kept.generation_metadata['translations']
    manual = plan.resolve({conflict.key: Manual('ours')})
    assert manual.generation_metadata['translations']['cue-1'] == 'ours'
    assert tr.records_of(manual)['cue-1']['source_text'] == '本地校完'
    assert tr.records_of(manual)['cue-1']['origin'] == 'manual'
    accepted = plan.resolve({conflict.key: 'theirs'})
    assert tr.records_of(accepted)['cue-1'] == tr.records_of(t)['cue-1']


def test_delete_vs_translation_does_not_resurrect_or_orphan(tmp_path):
    b, o, t = _three(tmp_path)
    del o.cues[2]
    tr.set_manual(t, 'cue-2', 'retain')
    plan = three_way_merge(b, o, t)
    conflict, = plan.conflicts
    assert conflict.missing == ('ours',) and conflict.cue_id == 'cue-2'
    with pytest.raises(ValueError):
        plan.resolve({conflict.key: Manual('invalid')})
    assert 'cue-2' not in tr.records_of(plan.resolve({conflict.key: 'ours'}))
    back = plan.resolve({conflict.key: 'theirs'})
    assert back.cues[2].id == 'cue-2' and tr.records_of(back)['cue-2']['text'] == 'retain'


def test_new_edits_same_id_and_out_of_order_rows(tmp_path):
    b, o, t = _three(tmp_path)
    t.cues[3].text = o.cues[3].text = '相同编辑'
    o.cues.append(StudioCue('new/1', 10, 90, 'A'))
    t.cues.append(StudioCue('new/1', 10, 90, 'B'))
    plan = three_way_merge(b, o, t)
    conflict, = plan.conflicts
    assert conflict.key == '/cues/new~11'
    assert plan.resolve({conflict.key: 'theirs'}).cues[-1].text == 'B'
    with pytest.raises(ValueError, match='不匹配'):
        plan.resolve({conflict.key: 'ours', 'unused': 'ours'})


def test_light_links_exact_local_bytes_no_copy_even_after_rename(tmp_path):
    p = _base(tmp_path)
    p.studio_state['account'] = dict(password='PRIVATE')
    p.generation_metadata['api_key'] = 'PRIVATE'
    light = team.pack_handoff(p, tmp_path / 'x.2bytehandoff', member='A')
    movie = Path(p.media.path)
    other = tmp_path / '另一个名字.mp4'
    movie.rename(other)
    movie.write_bytes(b'wrong!!' * 123456)
    with pytest.raises(ValueError, match='媒体'):
        team.unpack_handoff(light, tmp_path / '收件', media_roots=[movie])
    assert not (tmp_path / '收件').exists()
    opened = team.unpack_handoff(light, tmp_path / '收件', media_roots=[movie, other], available_fonts=())
    local = load_project(opened.project_path)
    assert Path(local.media.path) == other and Path(local.media_pool[0].canonical_source) == other
    assert not list(opened.project_path.parent.glob('*.mp4'))
    with ZipFile(light) as z:
        assert all(b'PRIVATE' not in z.read(name) for name in z.namelist())
    with pytest.raises(FileExistsError):
        team.pack_handoff(p, light, member='B')
    with pytest.raises(FileExistsError):
        team.unpack_handoff(light, opened.project_path.parent)


def test_full_media_font_proxy_and_evidence_survive_source_removal(tmp_path):
    p = _base(tmp_path)
    root = Path(__file__).resolve().parents[1]
    font = root / 'assets/fonts/Cubic11.ttf'
    proxy = tmp_path / 'proxy.mp4'
    proxy.write_bytes(b'preview')
    packed = team.pack_handoff(p, tmp_path / 'full.2bytehandoff', member='A', mode='full',
                               fonts=[font], proxies={p.media_pool[0].asset_id: proxy})
    Path(p.media.path).rename(tmp_path / 'unmounted')
    proxy.rename(tmp_path / 'off')
    info = team.unpack_handoff(packed, tmp_path / 'offline', available_fonts=())
    received = load_project(info.project_path)
    assert not info.manifest['external'] and info.mode == 'full'
    assert Path(received.media.path).read_bytes() == b'picture' * 123456
    assert Path(received.media_pool[0].video_metadata['proxy_path']).read_bytes() == b'preview'
    assert received.asr_evidence == p.asr_evidence
    assert next(info.project_path.parent.glob('*.ttf')).read_bytes() == font.read_bytes()


@pytest.mark.parametrize('name', [team.BRIEF, team.ANCESTOR, 'manifest.json', portable.PROJECT, '../escape'])
def test_integrity_and_publication(tmp_path, name):
    source = team.pack_handoff(_base(tmp_path), tmp_path / 'x.2bytehandoff', member='A')
    broken = tmp_path / 'bad.2bytehandoff'
    with ZipFile(source) as old, ZipFile(broken, 'w') as new:
        for key in old.namelist():
            new.writestr(key, b'{}' if key == name else old.read(key))
        if name.startswith('..'):
            new.writestr(name, 'no')
    with pytest.raises(ValueError):
        team.unpack_handoff(broken, tmp_path / 'unpublished')
    assert not (tmp_path / 'unpublished').exists() and not (tmp_path / 'escape').exists()


def test_untrusted_base_wrong_project_and_lost_receipt_refused(tmp_path):
    p = _base(tmp_path)
    out = team.pack_handoff(p, tmp_path / 'out.2bytehandoff', member='A')
    incoming = team.unpack_handoff(out, tmp_path / 'incoming', current=p, available_fonts=())
    with pytest.raises(ValueError, match='共同祖先'):
        team.merge_handoff(p, incoming, expected_revision='0' * 64)
    clone = deepcopy(incoming)
    clone.ancestor['fields']['cues'][1]['text'] = '篡改'
    with pytest.raises(ValueError, match='共同祖先'):
        team.merge_handoff(p, clone, expected_revision=incoming.base_revision)
    p.project_id = 'another'
    with pytest.raises(ValueError, match='另一份'):
        team.merge_handoff(p, incoming, expected_revision=incoming.base_revision)
    assert json.loads((incoming.project_path.parent / 'font-map.json').read_text('utf8'))


def test_existing_bundle_reader_stays_strict(tmp_path):
    out = team.pack_handoff(_base(tmp_path), tmp_path / 'out.2bytehandoff', member='A')
    with pytest.raises(ValueError):
        portable.verify_bundle(out)
    with pytest.raises(ValueError):
        team.Assignment('A', 500, 100)

def test_two_valid_trims_that_cross_require_one_interval_decision(tmp_path):
    b, o, t = _three(tmp_path)
    o.cues[0].start_ms = 3000
    t.cues[0].end_ms = 2500
    plan = three_way_merge(b, o, t)
    item, = plan.conflicts
    assert item.field == '@interval'
    assert plan.resolve({item.key: 'ours'}).cues[0].end_ms == 3200
    assert plan.resolve({item.key: 'theirs'}).cues[0].start_ms == 2200
    o.media_pool[0].canonical_source = 'changed.mp4'
    with pytest.raises(ValueError, match='变化'):
        plan.check_current(o)

@pytest.mark.parametrize('kind', ['included', 'omitted', 'substitute'])
def test_sender_pins_and_family_survive_another_machines_font_inventory(tmp_path, kind):
    from twobyteasr.caption_style.font_metadata import read_faces
    font = Path(__file__).resolve().parents[1] / 'assets/fonts/Cubic11.ttf'
    p = _base(tmp_path)
    style = p.styles[0]
    if kind != 'substitute':
        face = read_faces(str(font))[0]
        style.font_family, style.font_file = face.family, str(font)
        style.font_weight, style.font_style_name = face.weight, face.style
    else:
        style.font_family, style.font_file = '微软雅黑', ''
    path = save_project(p, tmp_path / 'master.2byteproj')
    p = load_project(path)
    out = team.pack_handoff(path, tmp_path / 'out.2bytehandoff', member='A',
                            fonts=(font,) if kind != 'substitute' else ())
    copy = team.unpack_handoff(out, tmp_path / 'edit', current=p, available_fonts=['PingFang SC'])
    local = load_project(copy.project_path)
    local.cues[1].text = '同事改字'
    save_project(local, copy.project_path)
    back = team.pack_handoff(copy.project_path, tmp_path / 'return.2bytehandoff', member='B',
                             fonts=(local.styles[0].font_file,) if kind == 'included' else ())
    received = team.unpack_handoff(back, tmp_path / 'recv', current=p, available_fonts=['微软雅黑'])
    merged = team.merge_handoff(path, received).resolve()
    assert merged.cues[1].text == '同事改字' and merged.styles == p.styles

def test_real_studio_projection_after_trim_joins_source_ids(tmp_path):
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    path, ours, returned, _ = exchange(tmp_path)
    assert ensure_independent_captions(ours)
    assert ours.cues[0].id.startswith('cue-0#') and ours.cues[0].start_ms == 200
    info = team.unpack_handoff(returned, tmp_path / '返稿', current=ours, available_fonts=())
    plan = team.merge_handoff(ours, info, project_path=path)
    assert plan.conflicts[0].start_ms == 2200
    result = plan.resolve(decisions(plan.conflicts))
    check_result(result)
    assert result.cues[0].id == ours.cues[0].id
    assert result.cues[0].start_ms == 200
    assert result.studio_state['caption_timeline']['instances'].keys() == tr.records_of(result).keys()

@pytest.mark.parametrize('also_migrated', [True, False])
def test_source_to_timeline_receipts_and_new_cue_mapping(tmp_path, also_migrated):
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    from twobyteasr.timeline.studio_edit_commands import ripple_trim_command
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    b, o, t = _three(tmp_path)
    ripple_trim_command(o, 'start', 2000).redo()
    ensure_independent_captions(o)
    if also_migrated:
        ensure_independent_captions(t)
    SetCueFieldsCommand(t, 'cue-1', {'text': '同事修改'}, '编辑字幕').redo()
    tr.set_manual(t, 'cue-1', 'Changed')
    t.cues.append(StudioCue('extra', 12000, 12900, '多一条'))
    merged = three_way_merge(b, o, t).resolve()
    assert merged.cues[1].start_ms == 1400 and merged.cues[1].text == '同事修改'
    assert tr.records_of(merged)[merged.cues[1].id]['text'] == 'Changed'
    assert merged.cues[-1].start_ms == 10000
    row = merged.studio_state['caption_timeline']['instances']['extra']
    assert row['source_start_ms'] == 12000 and row['source_end_ms'] == 12900
    t.cues.append(StudioCue('cross', 100, 2800, '跨剪口'))
    with pytest.raises(ValueError, match='跨剪口'):
        three_way_merge(b, o, t)


def test_repeat_source_edit_joins_each_occurrence_without_adding_a_third(tmp_path):
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, store_sequence
    from twobyteasr.timeline.studio_media_pool import sync_primary_video_track_from_sequence
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    b, o, t = _three(tmp_path)
    seq = EditSequence(source_path=b.media.path, source_duration_ms=b.media.duration_ms, segments=[
        VideoSegment('a', b.media.path, 0, 14000, 0, 14000),
        VideoSegment('b', b.media.path, 0, 14000, 14000, 28000)])
    store_sequence(o, seq)
    sync_primary_video_track_from_sequence(o, seq)
    ensure_independent_captions(o)
    t.cues[1].text = '同事修改'
    tr.set_manual(t, 'cue-1', 'Changed')
    o.cues[1].text = '第一处自定义'
    plan = three_way_merge(b, o, t)
    item, = plan.conflicts
    merged = plan.resolve({item.key: 'ours'})
    assert [(c.id, c.start_ms, c.text) for c in merged.cues if c.id.startswith('cue-1')] == [
        ('cue-1#a', 3400, '第一处自定义'), ('cue-1#b', 17400, '同事修改')]
    assert set(tr.records_of(merged)) == {'cue-1#a', 'cue-1#b'}


def test_old_visible_text_cannot_undo_manual_clear_during_other_edit(tmp_path):
    p = _base(tmp_path)
    tr.set_manual(p, 'cue-2', 'old')
    tr.set_manual(p, 'cue-2', '')
    p.generation_metadata['translations']['cue-2'] = 'old'
    t = SubtitleProject.from_dict(payload(p))
    tr.set_manual(t, 'cue-1', 'unrelated')
    merged = three_way_merge(p, p, t).resolve()
    assert tr.records_of(merged)['cue-2']['cleared']
    assert 'cue-2' not in merged.generation_metadata['translations']
    assert tr.records_of(merged)['cue-1']['text'] == 'unrelated'

@pytest.mark.parametrize("trim", [0, 2000])
@pytest.mark.parametrize("theirs_also_retimes", [True, False])
def test_projected_base_never_borrows_the_editors_timing(tmp_path, trim, theirs_also_retimes):
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    from twobyteasr.timeline.studio_edit_commands import ripple_trim_command
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    b, o, t = _three(tmp_path)
    if trim:
        ripple_trim_command(o, 'start', trim).redo()
    ensure_independent_captions(o)
    ensure_independent_captions(t)
    SetCueFieldsCommand(o, o.cues[1].id, {'start_ms': 3600 - trim}, '编辑时间').redo()
    SetCueFieldsCommand(t, 'cue-1', {'text': '校对稿'}, '编辑字幕').redo()
    if theirs_also_retimes:
        SetCueFieldsCommand(t, 'cue-1', {'start_ms': 3800}, '编辑时间').redo()
    plan = three_way_merge(b, o, t)
    if theirs_also_retimes:
        item, = plan.conflicts
        assert item.field == 'start_ms'
        assert (item.base, item.ours, item.theirs) == (3400 - trim, 3600 - trim, 3800 - trim)
        assert plan.resolve({item.key: 'theirs'}).cues[1].start_ms == 3800 - trim
    result = plan.resolve({c.key: 'ours' for c in plan.conflicts})
    assert result.cues[1].text == '校对稿' and result.cues[1].start_ms == 3600 - trim

@pytest.mark.parametrize('removed_shot', [True, False])
def test_deleted_conflict_recovery_uses_the_surviving_film_clock(tmp_path, removed_shot):
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    from twobyteasr.timeline.studio_edit_commands import ripple_trim_command
    b, o, t = _three(tmp_path)
    ripple_trim_command(o, 'start', 3300 if removed_shot else 2000).redo()
    ensure_independent_captions(o)
    if not removed_shot:
        removed = o.cues.pop(0)
        del o.studio_state['caption_timeline']['instances'][removed.id]
    t.cues[0].text = '另一边修改'
    plan = three_way_merge(b, o, t)
    item, = plan.conflicts
    assert not any(c.id.startswith('cue-0') for c in plan.resolve({item.key: 'ours'}).cues)
    if removed_shot:
        with pytest.raises(ValueError, match='原声已被剪去'):
            plan.resolve({item.key: 'theirs'})
    else:
        kept = plan.resolve({item.key: 'theirs'})
        row = kept.cues[0]
        assert (row.start_ms, row.end_ms, row.text) == (200, 1200, '另一边修改')
        assert kept.studio_state['caption_timeline']['instances'][row.id]['source_start_ms'] == 2200


def test_already_cut_source_clock_new_caption_is_projected_once(tmp_path):
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    from twobyteasr.timeline.studio_edit_commands import ripple_trim_command
    b = _base(tmp_path)
    ripple_trim_command(b, 'start', 2000).redo()
    o, t = (SubtitleProject.from_dict(payload(b)) for _ in range(2))
    ensure_independent_captions(o)
    t.cues.append(StudioCue('added', 14000, 14900, '补充'))
    merged = three_way_merge(b, o, t).resolve()
    assert merged.cues[-1].start_ms == 12000
    assert merged.studio_state['caption_timeline']['instances']['added']['source_start_ms'] == 14000

def test_five_hundred_text_and_translation_edits_merge_with_returned_cut_without_choices(tmp_path):
    from tests.w18_handoff_sample import their_edit
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    from twobyteasr.timeline.studio_edit_commands import ripple_trim_command
    p = sample(tmp_path / 'shared.mp4', 500)
    o, t = (SubtitleProject.from_dict(payload(p)) for _ in range(2))
    their_edit(o)
    ripple_trim_command(t, 'start', 2000).redo()
    ensure_independent_captions(t)
    t.styles[0].primary_color = '#BBDD33'
    t.speakers[0].color = '#6633AA'
    plan = three_way_merge(p, o, t)
    assert not plan.conflicts
    merged = plan.resolve()
    assert len(merged.cues) == len(tr.records_of(merged)) == 500
    assert [c.text for c in merged.cues] == [c.text for c in o.cues]
    assert all(c.start_ms == 200 + i * 1200 and tr.records_of(merged)[c.id]['text'] == f'Line {i + 1}'
               for i, c in enumerate(merged.cues))
    assert merged.styles[0].primary_color == '#BBDD33' and merged.speakers[0].color == '#6633AA'
