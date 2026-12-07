def escape_like(term: str, escape_char: str = "\\") -> str:
    # BUG: fails to escape wildcards or backslash
    return term

def build_search_query(term: str) -> tuple[str, tuple[str, ...]]:
    # BUG: unsafe SQL string interpolation
    return (f"SELECT id FROM items WHERE name LIKE '%{term}%'", ())
