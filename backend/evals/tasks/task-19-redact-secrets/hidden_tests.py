from env_redact import redact_env_lines
def test_redact():
    out = redact_env_lines("PORT=8000\nAPI_KEY=sk-12345\n")
    assert "PORT=8000" in out and "sk-12345" not in out
