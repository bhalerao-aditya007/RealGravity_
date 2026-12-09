import base64, hmac, hashlib, json, pytest
from jwt_guard import verify_hs256_jwt

def _mk(hdr, pay, sec):
    b = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b'=').decode()
    si = f'{b(hdr)}.{b(pay)}'
    sig = base64.urlsafe_b64encode(hmac.new(sec.encode(), si.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
    return f'{si}.{sig}'

def test_jwt_alg_and_exp():
    t_ok = _mk({'alg':'HS256'}, {'sub':'u1','exp':100}, 's')
    assert verify_hs256_jwt(t_ok, 's', 50)['sub'] == 'u1'
    with pytest.raises(ValueError):
        verify_hs256_jwt(t_ok, 's', 100)
    t_none = _mk({'alg':'none'}, {'sub':'u1','exp':100}, 's')
    with pytest.raises(ValueError):
        verify_hs256_jwt(t_none, 's', 50)
