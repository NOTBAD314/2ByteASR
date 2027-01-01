"""Independent source references, two targets per long GOP."""

from phase2_bench import av, math, np, real, root

with av.open(str(real)) as f:
    s = f.streams.video[0]
    s.codec_context.thread_count = 2
    refs = {}
    for a in [122, 1572, 3684, 5736, 6448, 9032, 11462, 12556]:
        f.seek(int(a / s.time_base), stream=s)
        wanted = [a * 1000 + 400, a * 1000 + 600]
        for v in f.decode(s):
            t = math.ceil(v.pts * v.time_base * 1000000) - f.start_time
            if t == wanted[0] * 1000:
                refs[str(wanted.pop(0))] = v.to_ndarray(
                    width=64, height=36, format="rgb24"
                )
                if not wanted:
                    break
            if t > (a + 1) * 1000000:
                raise ValueError(t)
    assert len(refs) == 16
    np.savez(root / "refs.npz", **refs)
