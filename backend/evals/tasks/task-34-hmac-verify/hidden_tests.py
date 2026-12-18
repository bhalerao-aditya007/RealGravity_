import hmac, hashlib
from webhook_auth import verify_webhook_sig
def test_hmac():
    sig = hmac.new(b"sec", b"body", hashlib.sha256).hexdigest()
    assert verify_webhook_sig(b"sec", b"body", sig) is True
    assert verify_webhook_sig(b"sec", b"body", "bad") is False
    assert verify_webhook_sig(b"sec", b"body", "") is False
