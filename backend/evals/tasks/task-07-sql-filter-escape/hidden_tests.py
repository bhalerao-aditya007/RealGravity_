from query_builder import build_search_query, escape_like

def test_escape_like_and_parameterized_query():
    assert escape_like("a_b%c\\d") == "a\\_b\\%c\\\\d"
    sql, params = build_search_query("50%_off' ; DROP TABLE items;")
    assert "?" in sql or "%s" in sql
    assert "DROP TABLE" not in sql
    assert len(params) == 1 and "50\\%\\_off" in params[0]
