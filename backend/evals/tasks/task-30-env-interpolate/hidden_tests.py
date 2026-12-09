import pytest
from env_interp import interpolate_config

def test_env_allowlist():
    out = interpolate_config('url=${API_URL}', {'API_URL': 'https://x', 'SECRET': 'nope'}, {'API_URL'})
    assert out == 'url=https://x'
    with pytest.raises(ValueError):
        interpolate_config('${SECRET}', {'SECRET': 'nope'}, {'API_URL'})
    with pytest.raises(KeyError):
        interpolate_config('${API_URL}', {}, {'API_URL'})
