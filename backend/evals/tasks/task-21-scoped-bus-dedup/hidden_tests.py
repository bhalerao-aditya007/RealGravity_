from bus_dedup import EventBus

def test_scoped_dedup():
    bus = EventBus()
    assert bus.publish('r1', 'a1', 'prop', 'same') is True
    assert bus.publish('r1', 'a2', 'prop', 'same') is True
    assert bus.publish('r2', 'a1', 'prop', 'same') is True
    assert bus.publish('r1', 'a1', 'prop', 'same') is False
