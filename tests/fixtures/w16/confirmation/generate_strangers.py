"""Independent verification probes, same distribution as the frozen initial set."""
from pathlib import Path

import numpy as np

SEED = 2027011602
FOLDER = Path(__file__).resolve().parent


def generate(seed=SEED, count=8192, hard=2048, name='strangers'):
    rng = np.random.default_rng(seed)
    profiles = np.load(FOLDER.parent/'profiles.npy', allow_pickle=False).astype('float64')
    profiles /= np.linalg.norm(profiles, axis=1, keepdims=True)
    probes = rng.normal(size=(count,32))
    probes /= np.linalg.norm(probes, axis=1, keepdims=True)
    for n in range(hard):
        weight, base = rng.beta(4, 3), profiles[n%4]
        v = probes[count-hard+n]
        orthogonal = v - base.dot(v) * base
        v[:] = weight*base + np.sqrt(1-weight*weight)*orthogonal / np.linalg.norm(orthogonal)
    np.save(FOLDER/(name+'.npy'), probes.astype('<f4'), allow_pickle=False)


if __name__ == '__main__':
    generate()
    generate(seed=2027011603, count=4096, hard=4096, name='near-neighbours')
