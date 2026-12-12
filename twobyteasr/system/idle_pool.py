"""Retire idle native pixel workers without creating a timer for every frame."""
from concurrent.futures import ThreadPoolExecutor
from threading import Condition,Thread
from time import monotonic


class IdlePool:
    def __init__(self,max_workers,thread_name_prefix,*,idle_seconds=60):
        self.workers,self.prefix,self.idle=max_workers,thread_name_prefix,idle_seconds
        self.condition=Condition()
        self.executor=None
        self.used=0.

    def map(self,fn,items):
        with self.condition:
            if self.executor is None:
                self.executor=ThreadPoolExecutor(self.workers,thread_name_prefix=self.prefix)
                Thread(target=self._retire,daemon=True,name=self.prefix+'-idle').start()
            # Executor.map submits its futures before returning its iterator.
            result=self.executor.map(fn,items)
            self.used=monotonic()
            return result

    def _retire(self):
        with self.condition:
            while (delay:=self.used+self.idle-monotonic())>0:
                self.condition.wait(delay)
            old,self.executor=self.executor,None
        old.shutdown(wait=False,cancel_futures=False)
