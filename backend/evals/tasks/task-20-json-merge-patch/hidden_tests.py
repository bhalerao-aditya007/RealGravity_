from merge_patch import apply_merge_patch
def test_patch():
    res = apply_merge_patch({"a": 1, "b": {"c": 2, "d": 3}}, {"a": None, "b": {"c": 9}})
    assert "a" not in res and res["b"] == {"c": 9, "d": 3}
