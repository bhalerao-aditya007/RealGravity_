from semver_mod import satisfies

def test_semver_constraints():
    assert satisfies('1.4.2', '^1.2.0') is True
    assert satisfies('2.0.0', '^1.2.0') is False
    assert satisfies('1.2.9', '~1.2.3') is True
    assert satisfies('1.3.0', '~1.2.3') is False
    assert satisfies('2.1.0', '>=2.0.0') is True
