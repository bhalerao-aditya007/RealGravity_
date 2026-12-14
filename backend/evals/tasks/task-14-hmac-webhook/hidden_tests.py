import hmac, hashlib, pytest
from webhook import verify_signature

def test_hmac_verification():
    sec = 'topsecret'
    body = b'{"ok":true}'
    sig = hmac.new(sec.encode(), body, hashlib.sha256).hexdigest()
    assert verify_signature(sec, body, sig) is True
    assert verify_signature(sec, body, f'sha256={sig}') is True
    assert verify_signature(sec, body, 'deadbeef') is False
    with pytest.raises(ValueError):
        verify_signature('', body, sig)
