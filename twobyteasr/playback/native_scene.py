"""Keep the Studio editing handles over Rust-owned pictures without a follower decoder."""


def scene_type(original):
    class NativeScene(original):
        def prewarm(self, layers):
            if not getattr(self.parentWidget(), "native_playback", False):
                return super().prewarm(layers)
            # The Rust pool reads future cut and gap entries from the plan.

        def set_composition(self, layers, **options):
            if not getattr(self.parentWidget(), "native_playback", False):
                return super().set_composition(layers, **options)
            self._project_ms = int(options.get("project_ms", 0))
            self._paused = bool(options["paused"])
            self.audio_decision = options.get("audio_decision")
            selected = next(
                (layer for layer in layers if layer.get("clip_id") == self._selected_clip_id), None
            )
            if not self._paused or not selected:
                if self._base_layer is not None:
                    self.suspend()
                return
            self._base_layer = dict(selected)
            self._layers.clear()
            self._composes_base = False
            self._sync_viewport_geometry()
            self.show()
            self._redraw_now()

    return NativeScene
