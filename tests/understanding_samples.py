"""The annotated streams of ``tests/fixtures/long_video`` for the understanding tests, each read and analysed once."""
from functools import lru_cache
from pathlib import Path

from twobyteasr.media.understanding import corpus, engine

FOLDER = Path(__file__).parent / 'fixtures' / 'long_video'
DEV = ('a-creature', 'a-moba', 'a-souls')
FIRST_HELD_OUT = ('b-gacha', 'b-shooter', 'b-story')
HELD_OUT = ('c-creature', 'c-shooter', 'c-story')
ALL = ('demo-evening', *DEV, *FIRST_HELD_OUT, *HELD_OUT)


@lru_cache(maxsize=None)
def stream(name):
    return corpus.read(next(FOLDER.glob(f'*/{name}.stream.txt')))


@lru_cache(maxsize=None)
def analysed(name):
    """Shared between tests: read it, do not change it."""
    return engine.analyze(stream(name).source)
