"""Where a mesh goes when its pins are moved: the engine's own answer (``puppet/engine/arap.ts``) for many moments at
once, in numpy. For files that have to say it without the engine, such as a Spine project (``spine_export.py``); the
picture is always drawn by the engine.

The same two steps: positions that keep every triangle's shape as a similarity, then every triangle's rest edges turned
the way it was turned there and put together again. Pins are hard: a vertex each, and for a bend pin the vertices
around it. A piece of the mesh with one held vertex goes with it, one without stays.
"""
from __future__ import annotations

import numpy as np

MOST = 3000                         # vertices: the systems are solved whole
_FRAMES = 64                        # worked out together


class CannotHold(ValueError):
    """These pins do not settle where the mesh goes, or it is too large."""


class Held:
    """``points`` (n, 2) at rest, ``triangles`` (m, 3), ``pins`` [(x, y, kind)] of the document."""

    def __init__(self, points, triangles, pins):
        self.rest = np.asarray(points, float).reshape(-1, 2)
        triangles = np.asarray(triangles, int).reshape(-1, 3)
        count = len(self.rest)
        if count > MOST:
            raise CannotHold('too large')
        self.pins = np.array([pin[:2] for pin in pins], float).reshape(-1, 2)
        self.kinds = [pin[2] for pin in pins]
        self.vertices = [int(((self.rest - at) ** 2).sum(1).argmin()) for at in self.pins]
        holder = np.full(count, -1)
        for number, vertex in enumerate(self.vertices):
            if holder[vertex] >= 0:
                raise CannotHold('two pins on one vertex')
            holder[vertex] = number
        for number, vertex in enumerate(self.vertices):
            if self.kinds[number] == 'bend':
                for other in set(triangles[(triangles == vertex).any(1)].ravel().tolist()) - {vertex}:
                    if holder[other] >= 0:
                        raise CannotHold('two pins on one vertex')
                    holder[other] = number
        self.held = np.flatnonzero(holder >= 0)
        self.holder = holder[self.held]
        self._pieces(triangles)
        self._prepare()

    def _pieces(self, triangles):
        root = np.arange(len(self.rest))
        while True:                                     # every vertex takes the lowest number of its triangles
            least = root[triangles].min(1)
            after = root.copy()
            for corner in range(3):
                np.minimum.at(after, triangles[:, corner], least)
            if (after == root).all():
                break
            root = after
        held = np.bincount(root[self.held], minlength=len(root))
        self.with_one = []                              # (the vertices that go with it, its number in held)
        for number, vertex in enumerate(self.held):
            if held[root[vertex]] == 1:
                self.with_one.append((np.flatnonzero(root == root[vertex]), number))
        solved = held[root] >= 2
        self.free = np.flatnonzero(solved & ~np.isin(np.arange(len(root)), self.held))
        self.known = np.flatnonzero(solved[self.held])  # numbers in held
        self.triangles = triangles[solved[triangles[:, 0]]]

    def _prepare(self):
        triangles, rest, size = self.triangles, self.rest, len(self.rest)
        if not len(self.free):
            return
        similar, joined = np.zeros((2 * size, 2 * size)), np.zeros((size, size))
        for i, j, k in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):
            a, b, c = (triangles[:, n] for n in (i, j, k))
            along, out = rest[b] - rest[a], rest[c] - rest[a]
            length = (along ** 2).sum(1)
            if (length <= 0).any():
                raise CannotHold('a triangle with two vertices in one place')
            x, y = (out * along).sum(1) / length, (out[:, 0] * along[:, 1] - out[:, 1] * along[:, 0]) / length
            zero, one = np.zeros(len(a)), np.ones(len(a))
            places = np.stack([2 * a, 2 * a + 1, 2 * b, 2 * b + 1, 2 * c, 2 * c + 1], 1)
            for row in (np.stack([1 - x, -y, x, y, -one, zero], 1), np.stack([y, 1 - x, -y, x, zero, -one], 1)):
                np.add.at(similar, (places[:, :, None], places[:, None, :]), row[:, :, None] * row[:, None, :])
            for one_, other, value in ((a, a, 1), (b, b, 1), (a, b, -1), (b, a, -1)):
                np.add.at(joined, (one_, other), value)
        known = self.held[self.known]
        free2, known2 = (np.stack([2 * at, 2 * at + 1], 1).ravel() for at in (self.free, known))
        try:
            self.first = -np.linalg.solve(similar[np.ix_(free2, free2)], similar[np.ix_(free2, known2)])
            self.second = np.linalg.inv(joined[np.ix_(self.free, self.free)])
        except np.linalg.LinAlgError as exc:
            raise CannotHold('loose') from exc
        if not (np.isfinite(self.first).all() and np.abs(self.first).max(initial=0) < 1e6):
            raise CannotHold('loose')
        self.second_known = -self.second @ joined[np.ix_(self.free, known)]
        corners = rest[triangles]
        self.centred = corners - corners.mean(1, keepdims=True)
        self.edges = np.roll(corners, -1, 1) - corners

    def places(self, poses) -> np.ndarray:
        """(moments, n, 2) for ``poses`` (moments, pins, 4): each pin's x, y, rotation in radians and scale."""
        poses = np.asarray(poses, float).reshape(-1, len(self.kinds), 4)
        return np.concatenate([self._places(poses[at:at + _FRAMES]) for at in range(0, len(poses), _FRAMES)])

    def _places(self, poses):
        out = np.repeat(self.rest[None], len(poses), 0)
        wanted = np.empty((len(poses), len(self.held), 2))
        for number, (vertex, pin) in enumerate(zip(self.held, self.holder)):
            own = self.rest[self.vertices[pin]]
            if self.kinds[pin] == 'fixed':
                wanted[:, number] = self.rest[vertex]
                continue
            at = own + poses[:, pin, :2] - self.pins[pin]
            dx, dy = self.rest[vertex] - own            # nothing for the pin's own vertex
            cos, sin = (poses[:, pin, 3] * turn(poses[:, pin, 2]) for turn in (np.cos, np.sin))
            wanted[:, number] = at + np.stack([cos * dx - sin * dy, sin * dx + cos * dy], 1)
        for vertices, number in self.with_one:
            out[:, vertices] = self.rest[vertices] + (wanted[:, number] - self.rest[self.held[number]])[:, None]
        out[:, self.held] = wanted
        if not len(self.free):
            return out
        known = wanted[:, self.known]
        out[:, self.free] = (known.reshape(len(poses), -1) @ self.first.T).reshape(len(poses), -1, 2)
        corners = out[:, self.triangles]
        corners = corners - corners.mean(2, keepdims=True)
        dot = (self.centred * corners).sum((2, 3))
        cross = (self.centred[..., 0] * corners[..., 1] - self.centred[..., 1] * corners[..., 0]).sum(2)
        size = np.hypot(dot, cross)
        cos, sin = np.where(size > 0, dot / np.where(size > 0, size, 1), 1)[..., None], (cross / np.where(size > 0, size, 1))[..., None]
        ex, ey = self.edges[..., 0], self.edges[..., 1]
        turned = np.stack([cos * ex - sin * ey, sin * ex + cos * ey], -1)
        pulled = np.zeros_like(out)
        for corner in range(3):                         # +edge at its end, -edge at its start
            np.add.at(pulled, (slice(None), self.triangles[:, (corner + 1) % 3]), turned[:, :, corner])
            np.add.at(pulled, (slice(None), self.triangles[:, corner]), -turned[:, :, corner])
        out[:, self.free] = np.einsum('fv,nvk->nfk', self.second, pulled[:, self.free]) + np.einsum('fk,nkc->nfc', self.second_known, known)
        return out
