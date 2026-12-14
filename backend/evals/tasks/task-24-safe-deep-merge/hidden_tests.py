from merge_mod import deep_merge

def test_safe_deep_merge():
    a = {'cfg': {'a': 1, 'b': 2}}
    b = {'cfg': {'b': 9, 'c': 3}, '__proto__': {'polluted': True}}
    out = deep_merge(a, b)
    assert out == {'cfg': {'a': 1, 'b': 9, 'c': 3}}
    assert a == {'cfg': {'a': 1, 'b': 2}}
    assert '__proto__' not in out
