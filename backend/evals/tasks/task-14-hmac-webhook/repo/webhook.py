import hashlib

def verify_signature(secret: str, payload: bytes, signature: str) -> bool:
    return signature == hashlib.sha256(payload).hexdigest()
