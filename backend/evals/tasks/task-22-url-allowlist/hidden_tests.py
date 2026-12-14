from url_guard import is_allowed_host
def test_url_guard():
    assert is_allowed_host("https://api.example.com/v1", {"api.example.com"}) is True
    assert is_allowed_host("https://api.example.com" "@evil.com/v1", {"api.example.com"}) is False
    assert is_allowed_host("http://evil.com/?q=api.example.com", {"api.example.com"}) is False
