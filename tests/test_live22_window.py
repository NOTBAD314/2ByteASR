from pathlib import Path
import os
from tests.live22_driver import run

def test_offscreen_26():
    run(Path(os.environ['TWOBYTE_UNIFIED_HOME']),lambda name,**fields:print(name,fields,flush=True))

