import pytest
import orjson
from twobyteasr.projects.unified_document import encode_writer


@pytest.mark.parametrize("v", [2**70, -(2**71)])
def test_exact_numbers_only_at_the_native_boundary(v):
    data = {"field": [{"nested": v, "other": 2**63 + 5}]}
    assert orjson.loads(encode_writer(data, 0)) == data
    assert type(data["field"][0]["nested"]) is int
    with pytest.raises(ValueError, match="无法精确保存"):
        encode_writer({"field": [v + 1]}, 0)
