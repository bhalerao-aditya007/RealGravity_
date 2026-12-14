import pytest
from ssrf import validate_outbound_url

def test_ssrf_blocks_private():
    assert validate_outbound_url('https://example.com/api') == 'https://example.com/api'
    for bad in ('file:///etc/passwd', 'http://127.0.0.1:8000', 'http://localhost/x', 'http://169.254.169.254/latest', 'http://10.0.0.5/a', 'http://[::1]/a'):
        with pytest.raises(ValueError):
            validate_outbound_url(bad)
