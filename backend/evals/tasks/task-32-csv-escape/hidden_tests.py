from csv_safe import sanitize_csv_cell
def test_csv_escape():
    assert sanitize_csv_cell('=SUM(A1:A2)').startswith("'")
    assert sanitize_csv_cell('+cmd').startswith("'")
    assert sanitize_csv_cell('hello') == 'hello'
