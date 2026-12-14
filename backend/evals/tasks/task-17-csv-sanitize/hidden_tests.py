from csv_safe import sanitize_csv_cell

def test_csv_formula_escape():
    assert sanitize_csv_cell('hello') == 'hello'
    assert sanitize_csv_cell('=CMD()').startswith("'")
    assert sanitize_csv_cell('+1+1').startswith("'")
    assert sanitize_csv_cell('-2+3').startswith("'")
    assert sanitize_csv_cell('@SUM(A1)').startswith("'")
    assert sanitize_csv_cell('  =1+1').startswith("'")
