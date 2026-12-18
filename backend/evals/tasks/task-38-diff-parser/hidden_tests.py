from diff_parse import parse_modified_files
def test_diff():
    d = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n--- a/y.py\n+++ /dev/null\n"
    assert parse_modified_files(d) == ["x.py"]
