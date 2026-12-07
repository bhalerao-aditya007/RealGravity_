from python_pkg.core import process_data

def test_process_data_hidden():
    assert process_data("abc", 5) == "cba:8"
    assert process_data("", 2) == ":2"
