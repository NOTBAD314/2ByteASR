"""A request names its kind of work, and an unknown name is refused before it is sent. Two buttons used one that nobody
had ever registered: 参考纠错 with the AI and 快添词条 ended in 「Unknown input operation」 at every click."""
from pathlib import Path
import re

from twobyteasr.providers.provider_input_budget import POLICIES

PRODUCT = Path(__file__).resolve().parents[1]/'twobyteasr'


def test_every_name_in_the_program_is_registered():
    unknown = [(path.relative_to(PRODUCT).as_posix(), name) for path in PRODUCT.rglob('*.py') if 'acceptance' not in path.parts
               for name in re.findall(r'''operation_kind\s*=\s*['"]([a-z_]+)['"]''', path.read_text('utf-8')) if name not in POLICIES]
    assert not unknown
