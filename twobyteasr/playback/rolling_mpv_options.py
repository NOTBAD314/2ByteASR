"""File-local demux settings for the private rolling URL, leaving every other load alone."""
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time


_HOOK = """
local mp = require 'mp'
mp.add_hook('on_load', 10, function()
    local expected = mp.get_property_native('user-data/rolling-url')
    if mp.get_property('stream-open-filename') ~= expected and mp.get_property('path') ~= expected then return end
    mp.set_property('file-local-options/demuxer','mkv')
    if mp.get_property_native('user-data/rolling-pcm-clock') then mp.set_property('file-local-options/untimed','yes') end
    mp.set_property('file-local-options/demuxer-lavf-probe-info','no')
    mp.set_property('file-local-options/demuxer-lavf-probesize','64')
    mp.set_property('file-local-options/demuxer-seekable-cache','yes')
    mp.set_property('file-local-options/cache-pause-initial','no')
end)
mp.set_property_native('user-data/rolling-hook-v1', true)
"""


def install(controller, url, alive, complete, *, pcm_clock=False):
    def call(*args):
        response = controller._send(list(args), timeout=.5)
        return response.get("data") if isinstance(response, dict) and ("data" in response or "error" in response) else response

    def run():
        try:
            try:
                installed = call("get_property", "user-data/rolling-hook-v1")
            except (RuntimeError, OSError):
                installed = False
            if installed is not True:
                with TemporaryDirectory(prefix="rolling-mpv-") as folder:
                    script = Path(folder)/"rolling-file-options.lua"
                    script.write_text(_HOOK, encoding="utf8")
                    call("load-script", str(script))
                    end = time.monotonic()+.75
                    while alive() and time.monotonic() < end:
                        try:
                            if call("get_property", "user-data/rolling-hook-v1") is True:
                                break
                        except (RuntimeError, OSError):
                            pass
                        time.sleep(.005)
                    else:
                        raise RuntimeError("file-local preview options unavailable")
            if alive():
                call("set_property","user-data/rolling-pcm-clock",bool(pcm_clock))
                call("set_property", "user-data/rolling-url", url)
                complete({"status":"attach", "url":url})
        except (OSError, RuntimeError, ValueError) as exc:
            if alive():
                complete({"status":"failed", "reason":str(exc)})
    threading.Thread(target=run, daemon=True, name="rolling-mpv-options").start()
