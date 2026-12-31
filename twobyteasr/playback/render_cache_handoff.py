"""Warm an inaudible cache follower while the original picture and media clock continue."""
from pathlib import Path


def aligned(frame,runtime,layer,token,fps):
    if (frame is None or runtime._seek_token!=token or frame.epoch!=runtime._epoch
            or frame.generation!=runtime.generation or frame.path!=str(Path(layer['source_path']))):
        return False
    pts=frame.pts_ms
    end=frame.frame_end_ms if frame.frame_end_ms>pts else pts+1000/fps
    return pts<=layer['source_ms']<end


class FrameHandoff:
    def __init__(self):
        self.active=None
        self.warming=None

    def stage(self,scene,layer,token,paused,rate,fps):
        if not layer or rate<=0:
            self.active=None
            return None
        key=layer['clip_id']
        identity=(key,token)
        # Preserve the original decoders until a complete frame for this exact
        # source time and seek generation exists. No command goes to the master mpv.
        wanted={r['clip_id'] for r in scene._layers}|scene._warm_ids|{key}
        runtime=scene._player_for(key,layer['source_path'],wanted)
        scene._warm_ids.add(key)
        density = getattr(scene, 'devicePixelRatioF', lambda: 1.)() * scene._preview_scale
        runtime.set_preview_size(round(scene.width()*density), round(scene.height()*density))
        runtime.prepare(layer['source_path'])
        # A two-frame lead can keep every candidate in the future indefinitely.
        # The old paused still can be timestamp-correct but hundreds of ms old.
        if paused:self.warming=None
        elif self.warming!=identity:
            self.warming=identity
            self.paused_frame=runtime.last_frame
        target=layer['source_ms']
        # Aim at the current frame. The decoder already buffers ahead.
        runtime.request_frame(target,paused=paused,rate=rate,seek_token=token,
                              video_output_enabled=True,audio_output_enabled=False)
        frame=runtime.last_frame
        if paused:
            self.active=None
            return None
        if self.active==identity and runtime.frame_age_ms<66 and frame is not None and (
                frame.epoch==runtime._epoch and frame.generation==runtime.generation and
                runtime._seek_token==token and frame.path==str(Path(layer['source_path'])) and
                0<=target-frame.pts_ms<max(66,1500/fps)*rate):
            return layer
        if frame is not getattr(self,'paused_frame',None) and aligned(frame,runtime,layer,token,fps):
            self.active=identity
            return layer
        self.active=None
        return None
