from bucket import TokenBucket
def test_bucket():
    b = TokenBucket(2.0, 1.0)
    assert b.consume(2.0, 0.0) is True
    assert b.consume(1.0, 0.5) is False
    assert b.consume(1.0, 1.5) is True
