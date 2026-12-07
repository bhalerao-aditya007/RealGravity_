import pytest
from config_validator import validate_config

def test_validate_config_immutability_and_constraints():
    raw = {"host": "127.0.0.1", "port": 8080}
    out = validate_config(raw)
    assert "timeout_s" not in raw
    assert out["timeout_s"] == 30
    with pytest.raises(ValueError):
        validate_config({"port": 8080})
    with pytest.raises(ValueError):
        validate_config({"host": "localhost", "port": True})
    with pytest.raises(ValueError):
        validate_config({"host": "localhost", "port": 70000})
