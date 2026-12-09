"""A number field's default and limits must be finite numbers.

A request body can spell a number as Infinity or NaN (the JSON reader accepts both). Neither is a value a field can
hold or a limit that means anything, and neither can be written into the stored document, so the field doors refuse
them with a sentence.
"""
import json
import math

import pytest

from app.routers import layer_fields


@pytest.mark.parametrize("spelling", ["Infinity", "-Infinity", "NaN", "1e999"])
def test_a_default_that_is_not_a_finite_number_is_refused(spelling):
    value = json.loads(spelling)          # as a request body would be read
    assert isinstance(value, float) and not math.isfinite(value)
    with pytest.raises(ValueError, match="finite"):
        layer_fields._validate_default("number", value)


@pytest.mark.parametrize("key", ["min", "max"])
@pytest.mark.parametrize("spelling", ["Infinity", "-Infinity", "NaN", "1e999"])
def test_a_limit_that_is_not_a_finite_number_is_refused(key, spelling):
    with pytest.raises(ValueError, match=f"{key} must be a finite number"):
        layer_fields._validate_constraints("number", {key: json.loads(spelling)})


def test_ordinary_numbers_are_kept_as_given():
    assert layer_fields._validate_default("number", 3) == 3
    assert layer_fields._validate_default("number", -2.5) == -2.5
    assert layer_fields._validate_default("number", 0.0) == 0.0
    assert layer_fields._validate_constraints("number", {"min": 0, "max": 1e12}) == {"min": 0, "max": 1e12}
