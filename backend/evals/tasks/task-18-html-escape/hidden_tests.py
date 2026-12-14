from html_safe import render_badge

def test_xss_escaped():
    out = render_badge('<script>alert(1)</script>', 'red" onclick="x()')
    assert '<script>' not in out
    assert '" onclick="' not in out
    assert '&lt;script&gt;' in out
