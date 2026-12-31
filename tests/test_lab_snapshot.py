"""A snapshot must pin live media once, including observation fields for recovery."""
from types import SimpleNamespace as NS
from contextlib import nullcontext
from dataclasses import dataclass
from twobyteasr.projects import unified_background as ub
from twobyteasr.projects.project_fields import formal_media
from twobyteasr.projects.studio_revisions import thaw_json


def test_only_one_pass_over_exposed_media(monkeypatch):
    @dataclass
    class Snapshot:
        media_pool: object=None
        content_token: int=1

    rows=[{'asset_id':str(i),'canonical_source':'film','available':True} for i in range(500)]
    project=NS(media_pool=rows)
    owner=NS(exposed={'media_pool'},_evidence={},snapshot=Snapshot(),_last_pin=(None,None),
             pin=lambda project,deep: Snapshot())
    calls=[]
    monkeypatch.setattr(ub,'access',lambda _:nullcontext())
    monkeypatch.setattr(ub,'_media_fields',lambda row: calls.append(row['asset_id']) or dict(row))
    snap,proof=ub._shared_fields(owner,project,deep=True)
    assert thaw_json(snap.media_pool)==rows
    assert thaw_json(proof[2]['media_pool'])==[formal_media(r) for r in rows]
    rows[0]['asset_id']='changed'
    assert thaw_json(snap.media_pool)[0]['asset_id']=='0'
    assert len(calls)==500
