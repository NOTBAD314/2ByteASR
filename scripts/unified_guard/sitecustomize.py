import os
import sys
from pathlib import Path
if os.environ.get("TWOBYTE_UNIFIED_HOME"):
    try:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
        from unified_sandbox import install
        install(os.environ["TWOBYTE_UNIFIED_HOME"])
    except BaseException:
        import traceback
        traceback.print_exc()
        os._exit(79)
