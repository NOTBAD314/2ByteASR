"""An export gives back what it took before the next one, or the next way of making the same film, asks for it.

PyAV closes an encoder or a decoder when the last reference to it goes; it offers no other way. A raised error keeps every local variable of
the functions it passed through, and with them the encoder, the decoder and their pictures on the card. Nobody else clears that away in time:
the program lets Python collect only on the window's thread, and only after its own memory has grown. The card's memory is not counted there.
"""
import logging
import subprocess
from traceback import clear_frames


def let_go(*errors):
    """Empty the functions an error has left behind it, those of its causes included. What still runs is not touched."""
    seen, waiting = set(), list(errors)
    while waiting:
        error = waiting.pop()
        if error is None or id(error) in seen:
            continue
        seen.add(id(error))
        clear_frames(error.__traceback__)
        waiting += (error.__cause__, error.__context__)


def stop_program(process, seconds=5):
    """End a program of ours. What stopped the export is the news, not a program that takes long to go."""
    if process.poll() is None:
        process.kill()
    try:
        process.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        logging.getLogger(__name__).warning('子程序 %s 结束后还没有退出', getattr(process, 'pid', ''))
