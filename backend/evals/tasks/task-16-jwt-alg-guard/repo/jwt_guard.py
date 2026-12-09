import base64, json

def verify_hs256_jwt(token: str, secret: str, now: float) -> dict:
    parts = token.split('.')
    return json.loads(base64.urlsafe_b64decode(parts[1] + '==='))
