from sse_mod import SSEParser

def test_sse_chunked_frames():
    p = SSEParser()
    assert p.feed('event: msg\ndata: hel') == []
    evs = p.feed('lo\ndata: world\n\n')
    assert evs == [{'event': 'msg', 'data': 'hello\nworld'}]
