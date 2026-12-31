"""Small Release differential check for a supplied project. Never writes the document."""
from __future__ import annotations

import argparse
import ctypes
import json
from pathlib import Path
import sys
from time import perf_counter_ns as now


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from twobyteasr.projects import native_journal as core

    lib = core._library()
    if not lib:
        raise SystemExit("Release library unavailable; build it with scripts/build_tubai_core.py")
    start = now()
    data = args.project.read_bytes()
    elapsed = lambda t: round((now()-t)/1e6, 4)
    report = {"bytes":len(data), "read_ms":elapsed(start), "artifact":lib._build, "runs":[]}
    start = now()
    expected = core._reference(data)
    report["reference_ms"] = elapsed(start)
    if not expected:
        raise SystemExit("This document does not exercise the large-journal path.")
    report["nodes"] = len(expected[1])
    report["detached_bytes"] = sum(map(len,expected[1].values()))

    # Same ctypes entry and bounded table used by the application. The scan
    # column includes the foreign call; the ping column is a separate check.
    for _ in range(3):
        start = now()
        table = (core._Span*core.LIMIT)()
        pointer = ctypes.c_char_p(data)
        ready = now()
        count = lib.tubai_journal_scan(pointer, len(data), table, core.LIMIT)
        scanned = now()
        if count != report["nodes"]:
            raise RuntimeError("invalid span count")
        spans = [(data[s.key:s.key+s.size].decode("utf8"),s.start,s.stop) for s in table[:count]]
        indexed = now()
        actual = core._assemble(data, spans)
        stopped = now()
        if actual != expected:
            raise RuntimeError("journal differs from reference")
        report["runs"].append(dict(input_ms=(ready-start)/1e6, scan_and_call_ms=(scanned-ready)/1e6,
                                   offsets_ms=(indexed-scanned)/1e6, copy_ms=(stopped-indexed)/1e6,
                                   total_ms=(stopped-start)/1e6))
        del actual
    start = now()
    for _ in range(1000):
        if lib.tubai_journal_abi() != core.ABI:
            raise RuntimeError("incompatible build")
    report["abi_ping_mean_us"] = (now()-start)/1e6
    print(json.dumps(report))


if __name__ == "__main__":
    main()
