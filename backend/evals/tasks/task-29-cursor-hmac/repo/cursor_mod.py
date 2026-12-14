import base64, json

def encode_cursor(offset: int, secret: str) -> str:
    return base64.urlsafe_b64encode(json.dumps({'o': offset}).encode()).decode()

def decode_cursor(token: str, secret: str) -> int:
    return json.loads(base64.urlsafe_b64decode(token))['o']
