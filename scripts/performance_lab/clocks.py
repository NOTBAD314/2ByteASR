"""Estimate the remote clock offset interval from a bracketed local exchange."""
import json
import subprocess
import sys
from pathlib import Path
from time import perf_counter_ns as tick


def check():
    cmd=[sys.executable,'-B','-I',str(Path(__file__).resolve())]
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as child:
        from threading import Timer
        timeout=Timer(8,child.kill)
        timeout.start()
        bounds=[]
        try:
            for _ in range(11):
                before=tick()
                child.stdin.write(b'x')
                child.stdin.flush()
                value=int(child.stdout.readline())
                after=tick()
                bounds.append((value-after,value-before))
        finally:
            timeout.cancel()
            child.stdin.close()
            child.wait(timeout=2)
    low=max(a for a,b in bounds)
    high=min(b for a,b in bounds)
    return dict(samples=len(bounds),offset_ns=[low,high],uncertainty_ns=high-low,
                shared_clock=low<=0<=high)


if __name__=='__main__':
    while sys.stdin.buffer.read(1):
        print(tick(),flush=True)
