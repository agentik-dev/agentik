"""n594-two-places R1: `two-places` compares each pair of values after one normalising step
(str, strip whitespace, strip one pair of surrounding quotes, lowercase), with no alias
resolution, and prints each value as written. The profile frontier says opus[1m] and high."""
import pytest

from test_g1_instructions import _rows, _sections, _settings, box  # noqa: F401  (the fixture)


@pytest.mark.parametrize("doc", [
    {"effortLevel": "High"},
    {"effortLevel": "high "},
    {"effortLevel": '"high"'},
    {"effortLevel": " 'HIGH' "},
    {"model": "OPUS[1M]"},
    {"model": '"opus[1m]"'},
    {"modelSettings": {"opus": {"effortLevel": "High"}}},
    {"effortLevel": "High", "model": "Opus[1m] ",
     "modelSettings": {"a": {"effortLevel": "'high'"}, "b": {"effortLevel": "HIGH"}}},
])
def test_r1_values_that_differ_in_case_space_or_quotes_give_no_row(box, doc):
    _settings(box, doc)
    assert _rows(box, sections=_sections(), name="two-places") == []


def test_r1_another_effort_gives_one_row_as_written(box):
    p = _settings(box, {"effortLevel": "low"})
    [(_, d, k)] = _rows(box, sections=_sections(), name="two-places")
    assert k == "warn"
    assert d == ("effort is set in two places: profile frontier says high; "
                 f"{p} says effortLevel low")


@pytest.mark.parametrize("model", ["opus", "claude-opus-5-5[1m]"])
def test_r1_another_model_string_gives_one_row_no_alias(box, model):
    p = _settings(box, {"model": model})
    [(_, d, k)] = _rows(box, sections=_sections(), name="two-places")
    assert k == "warn"
    assert d == f"model is set in two places: profile frontier says opus[1m]; {p} says model {model}"


def test_r1_a_value_that_differs_keeps_its_written_form(box):
    p = _settings(box, {"modelSettings": {"a": {"effortLevel": "High"},
                                          "b": {"effortLevel": "'Low'"}}})
    [(_, d, _)] = _rows(box, sections=_sections(), name="two-places")
    assert d.endswith(f"{p} says modelSettings.<model>.effortLevel for 2 models ('Low', High)")
