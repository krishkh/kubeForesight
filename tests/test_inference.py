import math

import pytest

from modules.inference import validate_feature_payload


def test_validate_feature_payload_reorders_features():
    bundle = {"feature_columns": ["a", "b"]}
    assert validate_feature_payload(bundle, {"b": 2, "a": 1}) == {
        "a": 1.0,
        "b": 2.0,
    }


def test_validate_feature_payload_rejects_schema_mismatch():
    bundle = {"feature_columns": ["a", "b"]}
    with pytest.raises(ValueError, match="missing"):
        validate_feature_payload(bundle, {"a": 1})
    with pytest.raises(ValueError, match="extra"):
        validate_feature_payload(bundle, {"a": 1, "b": 2, "c": 3})


def test_validate_feature_payload_rejects_non_finite_values():
    bundle = {"feature_columns": ["a"]}
    with pytest.raises(ValueError, match="finite"):
        validate_feature_payload(bundle, {"a": math.inf})
