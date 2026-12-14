"""The app's puppet painter: each frame drawn by the engine of the installed core pack (no Qt).

``picture._default_factory`` makes one ``EngineRenderer`` per lane once the core pack is installed. A lane
calls ``warm``, ``render`` and ``close`` on its own thread only, so a painter is not thread-safe; the two
lanes share only what is logged and which core packs were refused (under ``_lock``).

``warm()`` starts the engine (``engine_process.start``: the pack's checks, then hello). The lane calls it
after making the painter and again before the next frame after a frame failed; a painter whose engine
still answers hello keeps it. A refusal before any process exists (not installed, outdated, entry file
changed, the app's Node missing) and an engine that speaks another protocol are ``picture.Unavailable``
with that code; the second is remembered for that core pack (``picture.renderer_identity()``), so a pack
too old for this app (0.1.0 speaks protocol 1) costs one engine process per run, not one every rest.
Other start failures (crashed, timeout, start_failed) raise as they are. The painter notes
``picture.renderer_identity()`` when it starts an engine; a warm-up after the core pack changed starts a
new engine instead of keeping the old one, and forgets the documents the old engine would not open.

``render(request)``:

- First the core pack: when ``picture.renderer_identity()`` (read at most every 0.5 s) is no longer what
  it was when this engine started (the pack was updated or removed), the engine is ended before it
  draws anything more and ``picture.Unavailable('core_pack_changed')`` is raised: the lane warms the
  painter up again at once, without a rest first, and a new engine from the new pack draws. After a
  removal that warm-up starts nothing (``Unavailable('not_installed')``): the lane rests and the layer
  shows its source. An engine stays running, with the old pack's folder as its working folder, until
  a frame is asked for or the lane is closed.
- The document comes from the local puppet library (``store.get_document``; opening a project adopts its
  documents into it), with the paths of its textures (``store.texture_path``); the last ``DOCUMENTS`` are
  kept by sha. One that cannot be had or is not valid: None (the layer shows its source), a warning once
  per sha, and the store is asked again after ``RECHECK_S``, not on every frame.
- It is opened the first time this engine draws it (``doc`` is its sha). An ``open`` request longer than
  the engine reads (64 MiB, a document with huge stored meshes) is never sent: None, logged once.
- The frame is drawn at the size of ``request.pixels`` with ARAP. Without an active sway chain
  (``physics.active_chains``: none, every one baked or on a hidden part) in the pose ``pose_at(document,
  binding, request.time_ms)``, as protocol 2 did. With one, by its number (``sim``, puppet/README.md):
  ``key`` the clip's ``clip_binding.performance_digest`` ('-' when it has none), ``fps`` and ``frame`` the
  request's, ``off`` its baked chains the document has, and the one pose of that frame, ``from`` the frame
  itself; or, when the frame is at most ``_SKIP`` after the last frame of that simulation (sha, key, fps)
  this engine drew or stepped (a player that skipped frames, a clip faster than 1x), the poses from the
  frame after that one, so the engine goes on from that state without a ``need_poses`` round trip. It
  starts from the latest state it holds in [from - 1, frame] and reads no pose before it, so the bytes are
  those of ``from`` the frame itself; when it holds none it answers ``need_poses`` as below. That memory goes
  with the engine and, for a document, when it is opened again. Every pose is sampled at
  ``physics.frame_ms(n, fps)`` and ``request.time_ms`` is not read.
  ``picture.puppet_picture`` makes ``time_ms`` ``frame * 1000 / fps``, the very float ``frame_ms`` gives
  (both divide the exact product, for any frame below 2^53 / 1000), so a clip samples its keys at the same
  time with and without chains; a request whose ``time_ms`` is another (only tests make one) draws its
  frame's pose. When the engine has no state to go on from it answers ``need_poses`` with ``from`` S: the
  poses S..frame are sampled (on this thread) and sent, the first in ``step`` requests of 4096 when there are
  more than 4096, the last 1..4096 with the ``render``; a second ``need_poses`` for the frame is engine
  trouble. A request line longer than the engine reads is not sent: None, logged once per document, and
  its number of poses remembered for the document and simulation, so no request of as many poses is
  sampled and written again. The poses of the frames before the one drawn hold only what the sway chains go by
  (``pose._poses``), the drawn frame's everything. The length is told without writing the poses (each at most one of
  the clip's ``_Asked.bounds``), the line written only when that bound is above the limit, so a request is written
  once, by ``engine_process``. The clip's ``sim`` parts, its bounds and the clip itself made ready (``pose.Clip``)
  are worked out once per (document, digest, fps), and a run of poses makes the clip ready once.
  ``unknown_doc`` (the engine keeps 8 documents): opened again, drawn once more (its simulations went with
  it, so that ``render`` may bring ``need_poses``, from 0). The frame comes back as a read-only (H, W, 4)
  uint8 view of the bytes the engine sent (BGRA, straight alpha, top row first, like ``request.pixels``):
  not copied, and safe for the caller to keep.
- What the engine refuses (``too_large``, ``bad_document``, ``newer_document``, ``bad_pose``,
  ``bad_texture``, ``bad_request``, and ``internal``, a defect of the engine for this one request): None,
  logged once per (sha, code); not a failure of the lane, which would rest every puppet for a document
  the user is still fixing. A document the engine will not open is not sent again by this painter;
  ``bad_texture`` and ``internal`` at ``open`` are tried again, store included, after ``RECHECK_S``.
- Engine trouble (``crashed``, ``timeout``, ``protocol_mismatch``, any other engine code, a frame of the
  wrong size): the engine is let go and the error raised. The lane rests, then warms this painter up
  again (a new engine) before its next frame, so the start-up never counts against a frame's wait.
  When opening one document ends the engine (``timeout``, ``crashed``) twice in a row, or drawing a frame
  of it does (each counted on its own; an open or a frame that succeeds clears its count), this painter
  never sends that document again, with one warning: one document cannot take the lane down every rest.
- A pose is all a frame is drawn from, so a parameter that breathes by itself, a named animation or a bone that moves
  gives another picture at another time like a key does; a clip with none of them has one pose and one picture.
- The preview painter keeps the last ``MEMORY_FRAMES`` frames it drew, each by its document and what it was
  asked with: asked again for the same document, size, core pack, data (its digest) and time, and for a
  simulated clip the same simulation and frame (key, fps, frame, off), as a paused or repainted preview
  asks, it hands that frame back without sampling the pose or asking the engine; the same pose of the same
  document at another time (a held stretch of a clip without chains) is handed back too, once sampled, and
  then kept under that time instead. So every puppet of a paused picture, up to ``MEMORY_FRAMES`` clips,
  each drawn once (late, when its frames are slower than the lane's wait), is handed back on the repaints
  after; with one frame for all documents, or one per document, two slow puppets (of one document) took
  turns and the preview repainted for ever. The least recently drawn frame goes first; a document's frames
  go when it is opened again, all when the engine ends or changes.
- The binding's data (every key but id, doc and fps) is sampled as it is, never copied, and its digest is
  ``clip_binding.performance_digest``'s, worked out once per record and found again by the record's
  containers: the one memo ``puppet_layer.frame_key`` asks too, so the painter and the caches keyed on
  ``frame_key`` give one record the same digest, and no frame costs time in proportion to the clip's keys
  for it. Writers replace a clip's puppet record (``clip_binding.bound``, ``physics.bake``, a project
  opened, an undo step); one changed in place keeps its old digest until it is replaced (see
  ``performance_digest``: the engine's simulation, this painter's memory and those caches go on under it).

``simulate(binding, last_frame)``: the drawn positions of every simulated pin of the clip's active chains for
frames 0..last_frame, ``{pin id: [x0, y0, x1, y1, ...]}`` (``physics.bake`` writes them into keys), from the
engine's ``simulate`` in pieces of at most PIECE frames from frame 0, each going on from the state the one
before left. Called on the painter's own thread. It starts the engine (the installed core pack's) and
opens the document as ``render`` does; a document it cannot have or the engine will not open, and a request
too long, raise ValueError; what the engine refuses or trouble with it raises
``engine_process.EngineUnavailable`` (trouble also lets the engine go: ``running`` tells), no engine at all
``picture.Unavailable``: baking must never quietly get nothing.
``simulation`` is the same as a generator that stops after every piece but the last and returns the
positions, for a lane that draws frames between two pieces. What those frames cost the engine (the state
the next piece goes on from, the document, the engine itself, started again by ``warm``) is made good: the
document is opened again, and when the engine answers ``need_poses`` the frames before the piece are
stepped through again in the same piece, which gives the same numbers. Only a core pack that changed
meanwhile ends it, with ``picture.Unavailable('core_pack_changed')``: positions of two engines are never
joined.

Timeouts, each inside what the lane waits (``picture.START_TIMEOUT_S``, ``picture.TIMEOUT_S``):
engine start and hello ``START_TIMEOUT_S - 1`` s (14 / 29), so the painter's own error comes before the
lane gives up on the warm-up; ``open`` the same, because opening a document (texture read and decoded,
mesh generated) is a start-up paid once per engine like the engine's own: when it takes longer than the
frame's wait that one frame times out, but the engine keeps the document and the next frame is quick,
instead of an engine ended mid-open and opened again after every rest; catching a simulation up after
``need_poses`` (each ``step`` and the ``render`` that brings the poses) and each ``simulate`` the same, for
the same reason: it is paid once per engine and clip, and the frames after it are quick; ``render``
``TIMEOUT_S`` (0.5 / 10, the lane's wait for a frame) plus 0.3 s, so the lane always gives up first and
alone decides the frame timed out: a frame that comes within the 0.3 s is a late frame for the lane (a
preview lane ends its rest with it), one that does not ends the engine; hello to an engine already
running, at most 2 s.
So a preview ``open`` slower than 0.5 s shows the source for the frames asked meanwhile, and its frame,
drawn late, ends the lane's rest at once (``on_recovered``: the preview repaints to the puppet); an
export ``open`` slower than 10 s leaves the frames asked for during the ``open`` and the rest after it
with the source picture. A jump far into a simulated clip is the same: the poses sampled and the catching
up, when slower than the wait, give the source first and the frame late.
"""
from __future__ import annotations

import json
import logging
import math
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Iterator, Mapping

import numpy as np

from . import clip_binding, engine_process, physics, picture, rig, store
from .pose import Clip, _number, _pose_bound, _poses, _rest_positions, _sampled, pose_at  # noqa: F401  (also used from here)

DOCUMENTS = 8               # parsed documents kept by each painter, the least recently drawn let go first
RECHECK_S = 5.0             # a document or texture that could not be had is asked for again after this long
# The preview painter keeps the last this many frames it drew, each by its document and what it was asked
# with (one per clip of a paused picture), so that every puppet of a paused picture is handed back on a
# repaint: W x H x 4 bytes each, about 2.7 MB at 1090 x 613 and 8.3 MB at 1920 x 1080, so at most about
# 11 / 33 MB, let go with the engine.
MEMORY_FRAMES = 4
SIM_POSES = 4096            # the most poses one request with ``sim`` may bring (puppet/README.md, protocol 3)
# The frames ``simulation`` works out at a time. The preview's frames wait for a piece, at most
# ``picture.TIMEOUT_S['preview']`` before they show the source, so it is far shorter than a request may be.
PIECE = 512
# A frame at most this many after the last one of its simulation the engine drew or stepped is asked with the
# poses of the frames between: a guess that the engine still holds that state, worth at most this many poses
# sampled and written for nothing when it does not (it then answers need_poses, as for any frame).
_SKIP = 30
_PING_S = 2.0               # warm() with an engine already running: hello within this
_START_MARGIN_S = 1.0       # engine start and open end this much before the lane's warm-up bound
_FRAME_MARGIN_S = 0.3       # a frame's engine timeout ends this much after the lane gave up on it
_REQUEST_LIMIT = 64 << 20   # the longest request line the engine reads (puppet/README.md, protocol 3)
_REQUEST_SLACK = 256        # the bytes of a request line besides its parameters: id, op, punctuation
_NO_DIGEST = '-'            # the simulation key of a clip without performance data
_MEMORY = 64               # documents refused or missing that a painter remembers
_CLIPS = 16                # clips made ready that a painter keeps: each holds its record's keys
_DEFORM = 'arap'
# Engine codes that refuse this document, pose or size: the layer shows its source; the engine is fine.
_REFUSALS = frozenset({'too_large', 'bad_document', 'newer_document', 'bad_pose', 'bad_texture', 'bad_request',
                       'internal'})
_FINAL_AT_OPEN = frozenset({'too_large', 'bad_document', 'newer_document', 'bad_request'})  # the same every time
# engine_process.start codes with no process left running: no painter, and no warning.
_UNAVAILABLE = frozenset({'not_installed', 'outdated', 'entry_tampered', 'node_missing', 'protocol_mismatch'})
_ENGINE_DOWN = frozenset({'timeout', 'crashed'})    # an open or a frame that ended the engine
_DOWNS = 2                  # ... this many times in a row for one document: this painter stops sending it

_log = logging.getLogger(__name__)
_lock = threading.Lock()
_logged: set[tuple[str, str]] = set()           # (document sha, code) already logged
_refused: dict[str, str] = {}                   # renderer_identity() -> why its engine cannot be used


def _log_once(sha: str, code: str, text: str, *args) -> None:
    with _lock:
        if (sha, code) in _logged:
            return
        _logged.add((sha, code))
    _log.warning(text, *args)


class _Document:
    __slots__ = ('document', 'textures')

    def __init__(self, document: dict, textures: list[dict]):
        self.document, self.textures = document, textures


def _line_length(params: dict) -> int:
    """The bytes of a request line with these parameters, as ``engine_process`` writes it (id and op within
    ``_REQUEST_SLACK``)."""
    text = json.dumps(params, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return len(text.encode('utf-8')) + _REQUEST_SLACK


def _request_length(sha: str, entry: _Document) -> int:
    """The bytes of the ``open`` request line for this document, as ``engine_process`` writes it."""
    return _line_length({'doc': sha, 'document': entry.document, 'textures': entry.textures})


def _sim_line_length(params: dict, bound: int, drawn: int | None = None) -> int:
    """At least the bytes ``_line_length`` gives for ``params``, a request whose ``sim`` brings poses of a
    clip whose ``_pose_bound`` is ``bound`` (``drawn``: that of the last pose, of the frame that is drawn), without
    writing the poses: the line without them, and the most they can take. The painter writes the line itself only
    when this is above the engine's limit."""
    sim = params['sim']
    count = len(sim['poses'])
    more = 0 if drawn is None or not count else drawn - bound
    return _line_length({**params, 'sim': {**sim, 'poses': []}}) + count * bound + more + max(count - 1, 0)


class _Asked:
    """What every frame of a clip is asked with: ``sim`` (``_simulation``), ``bounds`` (the most bytes of a pose that
    only a simulation goes by, and of one that is drawn) and the ``clip`` made ready."""
    __slots__ = ('sim', 'bounds', 'clip')

    def __init__(self, document, binding, fps: float, digest: str | None):
        self.clip = Clip(document, binding)
        self.sim = _simulation(document, binding, fps, digest)
        self.bounds = (0, 0) if self.sim is None else self.clip.bounds()


def _simulation(document, binding, fps: float, digest: str | None) -> dict | None:
    """The parts of a ``sim`` that stay the same for every frame of the clip (``key``, ``fps``, ``off``), or
    None when the clip has no active chain and is drawn from a pose alone; ``digest`` is the binding's
    performance digest."""
    if not physics.active_chains(document, binding):
        return None
    chains = {chain.get('id') for chain in document.get('chains', ()) if isinstance(chain, Mapping)}
    off = list(dict.fromkeys(name for name in physics.baked(binding) if name in chains))
    return {'key': _NO_DIGEST if digest is None else digest, 'fps': fps, 'off': off}


def _simulated_pins(document, chains: list[str]) -> list[str]:
    """The pins these chains simulate (each node but the root), in chain and node order."""
    nodes = {chain['id']: chain['nodes'] for chain in document['chains'] if chain.get('id') in chains}
    return [pin for name in chains for pin in nodes[name][1:]]


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


class _VideoMap(np.ndarray):
    """Read-only UV coordinates and the opacity of their single animated part."""
    opacity: float


class EngineRenderer:
    """``picture.Renderer`` drawing with the core pack's engine; see the module's text."""

    def __init__(self, purpose: str):
        self.purpose = purpose
        self._engine = None
        self._opened: set[str] = set()                          # documents open in this engine
        self._documents: OrderedDict[str, _Document] = OrderedDict()
        self._missing: dict[str, float] = {}                    # sha -> time.monotonic() to ask the store again
        self._unopenable: dict[str, str] = {}                   # sha -> why this painter never sends it
        self._downs: dict[tuple[str, str], int] = {}            # (sha, 'open' | 'render') -> engines ended in a row
        self._identity: str | None = None                       # renderer_identity() when the engine started
        # preview: (sha, key by time) -> (key by pose, frame) of the last MEMORY_FRAMES frames drawn
        self._memory: OrderedDict[tuple[str, tuple], tuple[tuple, np.ndarray]] = OrderedDict()
        # (sha, simulation key, fps) -> the fewest poses of a request found too long to send
        self._too_many: dict[tuple, int] = {}
        # (sha, simulation key, fps) -> the last frame of that simulation this engine drew or stepped
        self._last_frames: dict[tuple, int] = {}
        # (sha, performance digest, fps) -> its _Asked, worked out once, for the clips drawn last
        self._simulations: OrderedDict[tuple, _Asked] = OrderedDict()

    def _start_timeout(self) -> float:
        return max(1.0, picture.START_TIMEOUT_S[self.purpose] - _START_MARGIN_S)

    def warm(self) -> None:
        """Start the engine and check its hello, unless the one this painter has is the installed core
        pack's and still answers."""
        identity = picture.renderer_identity()
        if self._engine is not None:
            if identity == self._identity:
                try:
                    self._engine.call('hello', timeout=min(_PING_S, self._start_timeout()))
                    return
                except engine_process.EngineUnavailable:
                    pass
            self._let_go()
        if identity != self._identity:
            self._unopenable.clear()                            # another engine may open what this one would not
        with _lock:
            known = _refused.get(identity)
        if known is not None:
            raise picture.Unavailable(known)
        if picture.core_pack_busy():
            raise picture.Unavailable('core_pack_busy')
        try:
            engine = engine_process.start(timeout=self._start_timeout())
        except engine_process.EngineUnavailable as exc:
            if exc.code == 'protocol_mismatch':
                with _lock:
                    _refused[identity] = exc.code
            if exc.code in _UNAVAILABLE:
                raise picture.Unavailable(exc.code) from exc
            raise
        if picture.core_pack_busy():
            # The install or removal began while the engine started in the pack's folder: end it at once.
            engine.close()
            raise picture.Unavailable('core_pack_busy')
        self._engine, self._opened, self._identity = engine, set(), identity

    def render(self, request: picture.PuppetFrame) -> np.ndarray | None:
        """The engine's frame for ``request``, or None for the source picture; raises on engine trouble,
        and ``picture.Unavailable`` when the core pack changed since the engine started."""
        if self._engine is not None:
            identity = picture.renderer_identity()
            if identity != self._identity:
                self._let_go()
                _log.info('木偶动画核心包换了（%s → %s），%s 的引擎已结束，重新准备', self._identity, identity, self.purpose)
                raise picture.Unavailable('core_pack_changed')
        sha = request.binding.get('doc')
        if sha in self._unopenable:
            return None
        entry = self._document(sha)
        if entry is None:
            return None
        height, width = request.pixels.shape[:2]
        binding = request.binding
        video = binding.get('video') is True
        digest = clip_binding.performance_digest(binding)
        asked = self._simulation_of(sha, entry, binding, request.fps, digest)
        sim = asked.sim
        at = request.time_ms if sim is None else physics.frame_ms(request.frame, request.fps)
        if self._engine is None:
            self.warm()
        key = None
        if self.purpose == 'preview':                           # a paused or repainted preview asks again
            # The pose is pose_at(the document of sha, the clip's data, at), and the digest covers the data's
            # keys (None: no keys, the rest pose): the same frame is found before the pose is sampled.
            simulated = None if sim is None else (sim['key'], sim['fps'], request.frame, tuple(sim['off']))
            fast = (width, height, _DEFORM, self._identity, digest, at, simulated)
            kept = self._memory.get((sha, fast))
            if kept is not None:
                self._memory.move_to_end((sha, fast))
                return kept[1]
        pose = asked.clip.pose(at)
        if self.purpose == 'preview':                           # the same pose at another time: the same frame
            key = (width, height, _DEFORM, self._identity, pose, simulated, video)
            same = next((slot for slot, (seen, _frame) in self._memory.items() if slot[0] == sha and seen == key),
                        None)
            if same is not None:
                _seen, out = self._memory.pop(same)
                self._memory[(sha, fast)] = (key, out)
                return out
        stage = 'open'
        try:
            if sha not in self._opened and not self._open(sha, entry):
                return None
            try:
                stage = 'render'
                drawn = self._draw(sha, entry, request, binding, width, height, pose, sim, asked.bounds)
            except engine_process.EngineUnavailable as exc:
                if exc.code != 'remote' or exc.remote_code != 'unknown_doc':
                    raise
                self._opened.discard(sha)                       # the engine let it go: open it again, once
                stage = 'open'
                if not self._open(sha, entry):
                    return None
                stage = 'render'
                drawn = self._draw(sha, entry, request, binding, width, height, pose, sim, asked.bounds)
            if drawn is None:                                   # a request too long to send
                return None
            result, frame = drawn
        except engine_process.EngineUnavailable as exc:
            if exc.code == 'remote' and exc.remote_code in _REFUSALS:
                _log_once(sha, exc.remote_code, '木偶文档 %s 这一帧引擎不画（%s：%s），这一层用原图',
                          sha, exc.remote_code, exc.remote_message)
                return None
            self._let_go()
            if exc.code in _ENGINE_DOWN:
                self._took_down(sha, stage, exc.code)
            raise
        self._downs.pop((sha, 'render'), None)
        if ((result.get('width'), result.get('height'), result.get('format')) != (width, height, 'uv16le' if video else 'bgra8')
                or len(frame) != width * height * 4):
            self._let_go()
            raise engine_process.EngineUnavailable(
                'protocol_mismatch', f'引擎交回的帧是 {result!r}、{len(frame)} 字节，要的是 {width} × {height} BGRA')
        out = np.frombuffer(frame, np.uint8).reshape(height, width, 4)
        if video:
            out = out.view(_VideoMap)
            out.opacity = max(0., min(1., float(result.get('opacity', 1.))))
        out.flags.writeable = False             # over the frame's own bytearray, read-only: safe to hand out twice
        if key is not None:
            self._memory[(sha, fast)] = (key, out)
            while len(self._memory) > MEMORY_FRAMES:
                self._memory.popitem(last=False)
        return out

    def simulate(self, binding: Mapping, last_frame: int) -> dict[str, list[float]]:
        """``{pin id: [x0, y0, ..., x_last, y_last]}`` of every pin the clip's active chains simulate, frames
        0..``last_frame`` (see the module's text); ``{}`` when it has no active chain. Raises ValueError for a
        document it cannot use, ``engine_process.EngineUnavailable`` for what the engine refuses or trouble,
        ``picture.Unavailable`` when no engine can be started (no core pack, or one being installed)."""
        pieces = self.simulation(binding, last_frame)
        while True:
            try:
                next(pieces)
            except StopIteration as over:
                return over.value

    def simulation(self, binding: Mapping, last_frame: int) -> Iterator[None]:
        """``simulate`` one piece at a time: each ``next`` works out at most PIECE frames, and the generator
        returns the positions. ``render`` and ``warm`` may be called in between (see the module's text)."""
        if not _whole(last_frame) or last_frame < 0:
            raise ValueError(f'模拟要到的最后一帧必须是不小于 0 的整数（现在是 {last_frame!r}）')
        sha = binding.get('doc') if isinstance(binding, Mapping) else None
        entry = identity = None
        for first in range(0, last_frame + 1, PIECE):
            if first:
                yield
            installed = picture.renderer_identity()
            if self._engine is not None and installed != self._identity:
                self._let_go()                                  # the core pack changed: warm() starts the new one's
            if first and installed != identity:
                raise picture.Unavailable('core_pack_changed')
            if self._engine is None:
                self.warm()                                     # (forgetting what another engine would not open)
            if not first:
                identity = self._identity
                entry = None if sha in self._unopenable else self._document(sha)
                if entry is None:
                    why = self._unopenable.get(sha, '文档库里没有、读不出来或不合法')
                    raise ValueError(f'木偶文档 {sha} 现在用不了（{why}），不能模拟')
                chains = physics.active_chains(entry.document, binding)
                if not chains:
                    return {}
                out = {pin: [] for pin in _simulated_pins(entry.document, chains)}
                asked = self._simulation_of(sha, entry, binding, clip_binding.frame_rate(binding),
                                            clip_binding.performance_digest(binding))
            nodes = self._piece(sha, entry, binding, asked.sim, asked.bounds[0], set(out), first,
                                min(first + PIECE - 1, last_frame))
            for pin, values in out.items():
                values.extend(float(value) for value in nodes[pin])
        return out

    def meshes(self, binding: Mapping) -> dict[str, dict]:
        """``{mesh id: {'vertices', 'uvs', 'triangles'}}`` of the meshes the engine generates for the clip's document, as
        it draws them, for ``spine_export``; ``{}`` from an engine that cannot say or for a document it cannot open."""
        if self._engine is None:
            self.warm()
        sha = binding.get('doc')
        entry = None if sha in self._unopenable else self._document(sha)
        try:
            if entry is None or sha not in self._opened and not self._open(sha, entry):
                return {}
            found = self._engine.call('meshes', timeout=self._start_timeout(), doc=sha).get('meshes')
        except engine_process.EngineUnavailable as exc:
            if exc.code == 'remote':            # an engine from before this was asked for
                return {}
            self._let_go()
            raise
        return dict(found) if isinstance(found, Mapping) else {}

    @property
    def running(self) -> bool:
        """Whether this painter has an engine: after an error, whether the engine came through it."""
        return self._engine is not None

    def close(self) -> None:
        """End the engine; harmless when there is none or it was closed already."""
        self._let_go()

    # ---------------------------------------------------------------- inside

    def _let_go(self) -> None:
        engine, self._engine, self._opened = self._engine, None, set()
        self._memory.clear()
        self._last_frames.clear()
        if engine is not None:
            try:
                engine.close()
            except Exception as exc:
                _log.warning('木偶引擎（%s）没能关闭：%r', self.purpose, exc)

    def _remember(self, table: dict, sha: str, value) -> None:
        table.pop(sha, None)
        table[sha] = value
        while len(table) > _MEMORY:
            table.pop(next(iter(table)))

    def _simulation_of(self, sha: str, entry: _Document, binding: Mapping, fps: float,
                       digest: str | None) -> _Asked:
        """``_Asked`` of the clip, worked out once per (document, digest, fps): the digest covers every part of
        the binding it reads but its document and frame rate (the contract in
        ``clip_binding.performance_digest``), so each frame after the first costs a look-up."""
        slot = (sha, digest, fps)
        kept = self._simulations.get(slot)
        if kept is None:
            kept = self._simulations[slot] = _Asked(entry.document, binding, fps, digest)
            while len(self._simulations) > _CLIPS:
                self._simulations.popitem(last=False)
        self._simulations.move_to_end(slot)
        return kept

    def _document(self, sha: str) -> _Document | None:
        """The document without the parts switched off in it (``rig.drawn_document``: the engine, the poses and
        the simulated chains all go by what is left) and its textures' paths, from this painter's cache or the
        store; None when it cannot be had now (logged once per sha; the store is asked again after RECHECK_S)."""
        entry = self._documents.get(sha)
        if entry is not None:
            self._documents.move_to_end(sha)
            return entry
        now = time.monotonic()
        if now < self._missing.get(sha, now):
            return None
        try:
            document = rig.drawn_document(store.get_document(sha))
            textures = [{'id': texture['id'], 'path': os.path.abspath(store.texture_path(texture['sha256'])),
                         'sha256': texture['sha256']} for texture in document['textures']]
            entry = _Document(document, textures)
            length = _request_length(sha, entry)
        except (store.PuppetStoreError, ValueError, TypeError, OSError) as exc:
            self._remember(self._missing, sha, now + RECHECK_S)
            _log_once(sha, 'store', '木偶文档 %s 现在用不了，这一层用原图：%s', sha, exc)
            return None
        self._missing.pop(sha, None)
        if length > _REQUEST_LIMIT:
            self._remember(self._unopenable, sha, 'request_too_long')
            _log_once(sha, 'request_too_long', '木偶文档 %s 写成请求有 %d 字节，超过引擎能读的 %d 字节，这一层用原图',
                      sha, length, _REQUEST_LIMIT)
            return None
        self._documents[sha] = entry
        while len(self._documents) > DOCUMENTS:
            self._documents.popitem(last=False)
        return entry

    def _open(self, sha: str, entry: _Document) -> bool:
        """Open the document in this engine; False (logged once) when the engine refuses it."""
        try:
            self._engine.call('open', timeout=self._start_timeout(), doc=sha, document=entry.document,
                              textures=entry.textures)
        except engine_process.EngineUnavailable as exc:
            code = exc.remote_code if exc.code == 'remote' else ''
            if code not in _REFUSALS:
                raise
            if code in _FINAL_AT_OPEN:
                self._remember(self._unopenable, sha, code)
            else:               # bad_texture, internal: perhaps not for long (a texture put back)
                self._documents.pop(sha, None)
                self._remember(self._missing, sha, time.monotonic() + RECHECK_S)
            _log_once(sha, code, '木偶文档 %s 引擎打不开（%s：%s），这一层用原图', sha, code, exc.remote_message)
            return False
        self._opened.add(sha)
        self._downs.pop((sha, 'open'), None)
        for table in (self._memory, self._last_frames):          # its frames and simulations went with the old one
            for slot in [slot for slot in table if slot[0] == sha]:
                del table[slot]
        return True

    def _took_down(self, sha: str, stage: str, code: str) -> None:
        """Opening or drawing ``sha`` ended the engine (``code``: timeout or crashed). The second time in a row
        for the same stage, this painter stops sending it: one warning, and the source from now on."""
        downs = self._downs.get((sha, stage), 0) + 1
        self._remember(self._downs, (sha, stage), downs)
        if downs < _DOWNS:
            return
        self._remember(self._unopenable, sha, 'engine_down')
        _log_once(sha, 'engine_down', '木偶文档 %s 连续 %d 次%s时引擎停了（%s），这次运行不再画它，这一层用原图',
                  sha, downs, '打开' if stage == 'open' else '画帧', code)

    def _frame(self, sha: str, width: int, height: int, *, timeout: float | None = None,
               **what) -> tuple[dict, bytearray]:
        """``render`` with ``what`` (``pose`` or ``sim``); the frame's own timeout unless one is given."""
        if timeout is None:
            timeout = picture.TIMEOUT_S[self.purpose] + _FRAME_MARGIN_S
        op = 'videoUV' if what.pop('video', False) else 'render'
        return self._engine.call_frame(op, timeout=timeout, doc=sha, width=width, height=height, deform=_DEFORM,
                                       **what)

    def _may_send(self, sha: str, sim: dict, count: int) -> bool:
        """Whether a request of ``count`` poses of this simulation is worth building: fewer poses than one
        already found too long."""
        return count < self._too_many.get((sha, sim['key'], sim['fps']), math.inf)

    def _fits(self, sha: str, sim: dict, params: dict, bounds: tuple[int, int], *, note: bool = True) -> bool:
        """Whether a request line with ``params``, poses of ``sim`` within ``bounds`` (``_Asked``; a line that asks for
        a picture brings one that is drawn, the last), is short enough for the engine: told by ``_sim_line_length``, without writing the poses, and only when that is
        above the limit by the line itself (``engine_process`` writes it once more to send it). One that is
        not is logged once per document and its number of poses remembered (``_may_send``), so a far jump
        that cannot be sent does not sample and write the same poses again at every later frame; with
        ``note`` False neither (the frames skipped, which the frame alone may do without)."""
        length = _sim_line_length(params, bounds[0], bounds[1] if 'width' in params else None)
        if length > _REQUEST_LIMIT:
            length = _line_length(params)
        if length <= _REQUEST_LIMIT:
            return True
        if not note:
            return False
        count = len(params['sim']['poses'])
        slot = (sha, sim['key'], sim['fps'])
        self._remember(self._too_many, slot, min(count, self._too_many.get(slot, count)))
        _log_once(sha, 'sim_request_too_long', '木偶文档 %s 这一帧要补的姿势写成请求有 %d 字节，超过引擎能读的 %d 字节，'
                  '这一层用原图', sha, length, _REQUEST_LIMIT)
        return False

    def _draw(self, sha: str, entry: _Document, request: picture.PuppetFrame, binding: dict, width: int, height: int,
              pose: dict, sim: dict | None, bounds: tuple[int, int]) -> tuple[dict, bytearray] | None:
        """The engine's (result, frame) for the request, from ``pose`` alone or, with ``sim``, by the frame's
        number, catching the simulation up when the engine asks (see the module's text), the poses sampled from
        ``binding`` (the request's, ``bounds`` its ``_Asked.bounds``); None when a request it needs is too long
        to send."""
        video = binding.get('video') is True
        if sim is None:
            return self._frame(sha, width, height, pose=pose, video=video)
        frame = request.frame
        if not self._may_send(sha, sim, 1):
            return None
        slot = (sha, sim['key'], sim['fps'])
        start, last = frame, self._last_frames.get(slot)
        if last is not None and last < frame <= last + _SKIP and self._may_send(sha, sim, frame - last):
            start = last + 1                                    # the frames skipped since go first
        poses = [pose] if start == frame else _poses(entry.document, binding, sim['fps'], start, frame - 1) + [pose]
        asked = {**sim, 'frame': frame, 'from': start, 'poses': poses}
        params = {'doc': sha, 'width': width, 'height': height, 'sim': asked, 'deform': _DEFORM}
        if not self._fits(sha, sim, params, bounds, note=start == frame):
            if start == frame:
                return None
            start, asked = frame, {**sim, 'frame': frame, 'from': frame, 'poses': [pose]}
            params['sim'] = asked                               # the frame alone, rather than nothing
            if not self._fits(sha, sim, params, bounds):
                return None
        try:
            drawn = self._frame(sha, width, height, sim=asked, video=video)
        except engine_process.EngineUnavailable as exc:
            if exc.code != 'remote' or exc.remote_code != 'need_poses':
                raise
            start = exc.remote_detail.get('from')
        else:
            self._remember(self._last_frames, slot, frame)
            return drawn
        if not _whole(start) or not 0 <= start <= frame:
            raise engine_process.EngineUnavailable(
                'protocol_mismatch', f'引擎要第 {start!r} 帧起的姿势，画的是第 {frame} 帧')
        slow = self._start_timeout()                            # catching up: paid once, like an open
        try:
            while frame - start + 1 > SIM_POSES:
                last = start + SIM_POSES - 1
                if not self._may_send(sha, sim, SIM_POSES):
                    return None
                params = {'doc': sha, 'sim': {**sim, 'frame': last, 'from': start,
                                              'poses': _poses(entry.document, binding, sim['fps'], start, last)}}
                if not self._fits(sha, sim, params, bounds):
                    return None
                result = self._engine.call('step', timeout=slow, **params)
                if not isinstance(result, Mapping) or result.get('frame') != last:
                    raise engine_process.EngineUnavailable(
                        'protocol_mismatch', f'引擎推进到第 {last} 帧，回的是 {result!r}')
                self._remember(self._last_frames, slot, last)
                start = last + 1
            count = frame - start + 1
            if not self._may_send(sha, sim, count):
                return None
            asked = {**sim, 'frame': frame, 'from': start,
                     'poses': _poses(entry.document, binding, sim['fps'], start, frame - 1) + [pose]}
            if not self._fits(sha, sim, {'doc': sha, 'width': width, 'height': height, 'sim': asked,
                                         'deform': _DEFORM}, bounds):
                return None
            drawn = self._frame(sha, width, height, timeout=slow, sim=asked, video=video)
            self._remember(self._last_frames, slot, frame)
            return drawn
        except engine_process.EngineUnavailable as exc:
            if exc.code == 'remote' and exc.remote_code == 'need_poses':   # not again: the engine is not right
                raise engine_process.EngineUnavailable(
                    'protocol_mismatch', f'补上第 {start} 帧起的姿势后引擎又要第 {exc.remote_detail.get("from")!r} 帧起的'
                ) from exc
            raise

    def _piece(self, sha: str, entry: _Document, binding: Mapping, sim: dict, bound: int, pins: set[str], first: int,
               last: int) -> Mapping:
        """Where ``pins`` are drawn in frames ``first..last`` (at most PIECE), the document opened when this
        engine has it not (any more). What the engine refuses leaves it running; trouble lets it go."""
        for again in (False, True):
            try:
                if sha not in self._opened and not self._open(sha, entry):
                    why = self._unopenable.get(sha, 'bad_texture 或 internal')
                    raise ValueError(f'木偶文档 {sha} 引擎打不开（{why}），不能模拟')
                return self._simulated(sha, entry, binding, sim, bound, pins, first, last)
            except engine_process.EngineUnavailable as exc:
                code = exc.remote_code if exc.code == 'remote' else ''
                if code == 'unknown_doc' and not again:
                    self._opened.discard(sha)                   # the engine let it go: open it again, once
                    continue
                if code in _REFUSALS:
                    raise
                self._let_go()
                if code == 'need_poses':                        # poses it was just sent, or that make no sense
                    raise engine_process.EngineUnavailable(
                        'protocol_mismatch', f'从第 {first} 帧模拟，引擎却要第 {exc.remote_detail.get("from")!r} 帧起的姿势'
                    ) from exc
                raise

    def _simulated(self, sha: str, entry: _Document, binding: Mapping, sim: dict, bound: int, pins: set[str],
                   first: int, last: int) -> Mapping:
        """``_piece`` of a document that is open. An engine that has no state to go on from is stepped once
        through the frames it asks for, up to ``first``."""
        slow = self._start_timeout()
        piece = self._run(sha, entry, binding, sim, bound, first, last)
        try:
            result = self._engine.call('simulate', timeout=slow, **piece)
        except engine_process.EngineUnavailable as exc:
            start = exc.remote_detail.get('from') if exc.code == 'remote' and exc.remote_code == 'need_poses' else None
            if not _whole(start) or not 0 <= start < first:
                raise
            for n in range(start, first, SIM_POSES):
                self._engine.call('step', timeout=slow, **self._run(sha, entry, binding, sim, bound, n,
                                                                    min(n + SIM_POSES, first) - 1))
            result = self._engine.call('simulate', timeout=slow, **piece)
        nodes = result.get('nodes') if isinstance(result, Mapping) else None
        count = 2 * (last - first + 1)
        if (not isinstance(nodes, Mapping) or (result.get('from'), result.get('frame')) != (first, last)
                or set(nodes) != pins
                or any(not isinstance(nodes[pin], list) or len(nodes[pin]) != count
                       or any(_number(value) is None for value in nodes[pin]) for pin in pins)):
            raise engine_process.EngineUnavailable(
                'protocol_mismatch', f'模拟第 {first}–{last} 帧的图钉 {sorted(pins)}，引擎回的不对：{str(result)[:300]}')
        return nodes

    def _run(self, sha: str, entry: _Document, binding: Mapping, sim: dict, bound: int, first: int, last: int) -> dict:
        """The parameters of a ``step`` or ``simulate`` over frames ``first..last``; ValueError when the request
        would be longer than the engine reads, told as ``_fits`` does (``bound`` the poses' ``_pose_bound``)."""
        params = {'doc': sha, 'sim': {**sim, 'frame': last, 'from': first,
                                      'poses': _poses(entry.document, binding, sim['fps'], first, last)}}
        length = _sim_line_length(params, bound)
        if length > _REQUEST_LIMIT and (length := _line_length(params)) > _REQUEST_LIMIT:
            raise ValueError(f'木偶文档 {sha} 第 {first}–{last} 帧的模拟请求有 {length} 字节，超过引擎能读的 '
                             f'{_REQUEST_LIMIT} 字节')
        return params
