"""Garmin Connect sign-out deletes only the token folder."""
from wristmodes import connect


def test_logout_and_status(tmp_path, monkeypatch):
    tokens = tmp_path / "connect-tokens"
    monkeypatch.setattr(connect, "TOKENS", tokens)
    assert "Not signed in" in connect.status()
    assert "nothing to delete" in connect.logout()
    tokens.mkdir()
    (tokens / "session.json").write_text("{}")
    assert "Signed in" in connect.status()
    assert "Signed out" in connect.logout()
    assert not tokens.exists() and tmp_path.exists()
