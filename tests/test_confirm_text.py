import pytest

from jarvis.confirm_text import parse_yes_no


@pytest.mark.parametrize("text", ["Yes", "yes, go ahead", "Yeah.", "yep", "sure", "do it", "Confirm",
                                  "affirmative", "please do", "Go ahead."])
def test_yes(text):
    assert parse_yes_no(text) is True


@pytest.mark.parametrize("text", ["no", "no don't", "Nope.", "cancel", "stop", "abort", "negative",
                                  "don't do that"])
def test_no(text):
    assert parse_yes_no(text) is False


@pytest.mark.parametrize("text", ["maybe later", "", "no, do it", "yes no", "what?", "I don't know"])
def test_unclear(text):
    assert parse_yes_no(text) is None
