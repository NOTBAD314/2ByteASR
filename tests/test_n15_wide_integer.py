"""Round-trip exact integer types without accepting lossy input."""
import json

import pytest
from twobyteasr.projects.project_read_cache import plain_json


def test_nested_integer_kind_and_rejected_neighbour():
    def read(number):
        data = {"generation_metadata": {"outer": [number, 3.0]}}
        return plain_json(json.dumps(data).encode())["generation_metadata"]["outer"]

    first, second = read(2 ** 70)
    assert type(first) is int and first == 2 ** 70
    assert type(second) is float and second == 3
    with pytest.raises(ValueError, match="无法精确保存"):
        read(2 ** 70 + 1)
