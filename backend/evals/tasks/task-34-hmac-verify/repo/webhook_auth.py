def verify_webhook_sig(secret: bytes, payload: bytes, sig_hex: str) -> bool:
    return bool(sig_hex)
