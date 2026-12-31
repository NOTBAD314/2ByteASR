"""Compact preview for the one linked, unity-rate, dry primary stream.

The full graph remains the reference for export, dub selection, envelopes,
overlap, stems, effects and rate changes. A continuous decoder run owns its
source interval; only the current layer needs a per-frame dictionary.
"""
from __future__ import annotations

from bisect import bisect_right
from pathlib import Path


class LinkedPreview:
    @classmethod
    def build(cls, project, plan):
        from ..projects.unified_document import attached
        if (not attached(project) or len(project.video_tracks)!=1 or len(project.audio_tracks)!=1
                or len(project.av_track_groups)!=1 or plan.windows or plan.mattes is not None
                or len(project.video_tracks[0].clips)<64):
            return None
        video,audio,group=project.video_tracks[0],project.audio_tracks[0],project.av_track_groups[0]
        if (not group.linked or group.video_track_id!=video.id or group.audio_track_id!=audio.id
                or video.id!=plan.primary_track_id or not (video.enabled and audio.enabled)
                or video.muted or audio.muted or audio.stream_ordinal>=0
                or len(audio.clips)!=len(video.clips)):
            return None
        from ..projects.document_read import read_fields
        state=read_fields(project,'studio_state')
        if (any(state.get(k) for k in ('clip_transitions','audio_keyframes','audio_stem_replacements',
                                      'av_sync_overrides','audio_solo_track_ids'))
                or state.get('audio_master_mode')=='manual'):
            return None
        from .audio_playback_graph import solo_track_ids
        from .audio_graph import _stream_start_ms
        from ..media.audio_streams import stream_by_ordinal
        from ..timeline.studio_media_pool import asset_has_video
        if solo_track_ids(project):
            return None
        first=video.clips[0]
        asset=plan.assets.get(first.asset_id)
        if (not asset or asset.offline or not asset_has_video(asset)
                or (asset.audio_metadata or {}).get('has_audio') is not True
                or _stream_start_ms(asset,0) or (stream_by_ordinal(asset,0) or {}).get('start_ms')):
            return None
        source=Path(asset.canonical_source)
        if not source.is_absolute() or source.suffix.lower() not in {'.mp4','.mkv','.mov','.flv'}:
            return None
        from ..projects.studio_project import VideoTransform
        from ..timeline.studio_track_gain import track_gain_db
        from .project_loudness import project_gain_db
        default=VideoTransform()
        starts, records, runs=[], [], []
        end=0
        plain=True
        for v,a in zip(video.clips,audio.clips):
            if 'playbackPitchV1' in v.effects:
                return None  # Pitch-only edits also need the ordinary mixer.
            if v.effects.keys()-{'blendMode','chromaKey'}:
                plain=False
            begin,stop,src,out=v.timeline_in_ms,v.timeline_out_ms,v.source_in_ms,v.source_out_ms
            if (v.asset_id!=asset.asset_id or a.asset_id!=v.asset_id or a.linked_video_clip_id!=v.id
                    or a.stream_index!=0 or not v.enabled or not v.audio_enabled or not a.enabled
                    or a.gain_db or v.playback_rate!=1 or getattr(a,'playback_rate',1)!=1
                    or v.transform!=default or (v.effects.get('blendMode') or 'normal')!='normal'
                    or (v.effects.get('chromaKey') or {}).get('enabled')
                    or begin<end or stop<=begin or src<0 or out>asset.duration_ms or out-src!=stop-begin
                    or (begin,stop,src,out)!=(a.timeline_in_ms,a.timeline_out_ms,a.source_in_ms,a.source_out_ms)):
                return None
            starts.append(begin)
            records.append((v.id,a.id,begin,stop,src,out))
            if runs and runs[-1][1]==begin and runs[-1][3]==src:
                runs[-1][1],runs[-1][3]=stop,out
            else:
                runs.append([begin,stop,src,out])
            end=stop
        if end>plan.duration_ms:
            return None
        self=cls()
        self.plain=plain
        self.track=video.id
        sequence = getattr(getattr(project, '_edit_sequence_runtime', None), 'sequence', None)
        self.aligned = (sequence is not None and len(sequence.segments) == len(records) and all(
            s.id == row[0] and s.timeline_in_ms == row[2] and s.timeline_out_ms == row[3]
            for s, row in zip(sequence.segments, records)))
        self.starts=starts
        self.records=records
        self.runs=runs
        self.run_starts=[r[0] for r in runs]
        self.template=dict(track_id=video.id,audio_track_id=audio.id,track_name=video.name,
            asset_id=asset.asset_id,source_path=asset.canonical_source,audio_unprobed=False,
            stream_index=0,stream_start_ms=0.,playback_rate=1.,gain_db=track_gain_db(project,audio.id),
            project_gain_db=project_gain_db(project),audio_enabled=True,track_muted=False,audio_only=False,
            audio_only_source=False,primary_media=True)
        self.prepare_cuts(plan,str(source))
        return self

    def prepare_cuts(self,plan,path):
        from .project_edl import EditList
        from .cut_preview import CutRun,PrimaryCutPreview
        audio=self.template
        gain=audio['gain_db']+audio['project_gain_db']
        picture=[]
        sound=[]
        previous=0
        for begin,end,src,out in self.runs:
            if begin>previous:
                picture.append(CutRun('',0,begin-previous,None,0.))
            picture.append(CutRun(path,src,out,None,0.))
            sound.append((begin,end,src,audio['audio_track_id'],audio['source_path'],0,gain,0.,[]))
            previous=end
        if previous<plan.duration_ms:
            picture.append(CutRun('',0,plan.duration_ms-previous,None,0.))
        self.edl=EditList(self.track,tuple(picture),plan.duration_ms,tuple(sound)) if len(picture)>1 else None
        self.preview=None
        if len(picture)==len(sound)>1 and plan.duration_ms==plan.graph_duration_ms:
            cuts=tuple(CutRun(path,r[2],r[3],0,gain) for r in self.runs)
            self.preview=PrimaryCutPreview(self.track,cuts,plan.duration_ms)

    def layer(self,row):
        v,a,begin,end,src,out=row
        return dict(self.template,clip_id=v,audio_clip_id=a,timeline_in_ms=begin,timeline_out_ms=end,
                    source_in_ms=src,source_out_ms=out,audio_envelopes=[])

    def at(self,ms):
        i=bisect_right(self.starts,ms)-1
        if i<0 or self.records[i][3]<=ms:
            return ()
        return (self.layer(self.records[i]),)

    def span(self,ms):
        run=self.runs[bisect_right(self.run_starts,ms)-1]
        return (*run,self.template['asset_id'],0,0.)

    def graph(self):
        rows=[self.layer(record) for record in self.records]
        return dict(version=1,inputs=rows,segments=[dict(row) for row in rows],solo_track_ids=[],
                    mix_order=[self.track],pitch='preserve',preview_rate_in_graph=False,clip_transitions=[])

