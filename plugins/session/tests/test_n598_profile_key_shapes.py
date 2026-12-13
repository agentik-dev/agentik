"""Wish-list row n598 (ux3-starter-edges review 2 F1): a user file whose `defaults:` holds a
`profile:` key with no usable value (empty, a number, a list) resolves to starter, and `run`'s
words then say to change that line, never to add a second `profile:` (a duplicate key that
`setup --yes` refuses). Each case writes its own user file under tmp_path, never the live HOME.
"""
import pytest

from claude_session import cli, resolver


def _env(tmp_path, text):
    home = tmp_path / "home"
    user = home / ".claude" / "agentik" / "profiles.yaml"
    user.parent.mkdir(parents=True)
    user.write_text(text)
    return {"HOME": str(home)}


@pytest.mark.parametrize("value", ["", ' ""', " 3", " [starter]"])
def test_a_profile_key_without_a_name_is_changed_not_added(tmp_path, value):
    env = _env(tmp_path, f"defaults:\n  profile:{value}\n")
    assert resolver.user_profile(env) is None
    lines = cli.starter_lines(env)
    assert any("change the `profile:` line" in ln for ln in lines), lines
    assert not any(ln.strip() == "defaults:" for ln in lines), lines


def test_a_defaults_with_no_profile_key_keeps_the_block_form(tmp_path):
    env = _env(tmp_path, "defaults:\n  model: opus\n")
    lines = cli.starter_lines(env)
    assert any(ln.strip() == "defaults:" for ln in lines), lines


def test_no_user_file_keeps_the_block_form(tmp_path):
    lines = cli.starter_lines({"HOME": str(tmp_path / "nohome")})
    assert any(ln.strip() == "defaults:" for ln in lines), lines
