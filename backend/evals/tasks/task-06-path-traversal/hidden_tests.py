import pytest
from safe_path import safe_join

def test_safe_join_blocks_traversal_and_prefix_collision(tmp_path):
    base = tmp_path / "app"
    base.mkdir()
    ok = safe_join(str(base), "sub/file.txt")
    assert ok.endswith("file.txt")
    with pytest.raises(ValueError):
        safe_join(str(base), "../app_secret/key.txt")
    with pytest.raises(ValueError):
        safe_join(str(base), "/etc/passwd")
