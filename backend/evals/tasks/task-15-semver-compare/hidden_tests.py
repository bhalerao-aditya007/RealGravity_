from semver import compare_semver
def test_semver():
    assert compare_semver("1.2.10", "1.2.3") == 1
    assert compare_semver("1.2.3", "1.2.3") == 0
    assert compare_semver("0.9.9", "1.0.0") == -1
