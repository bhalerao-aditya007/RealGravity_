import pytest
from cron_mod import matches_cron

def test_cron_fields():
    assert matches_cron('*/15 9-17 * * *', 30, 12) is True
    assert matches_cron('*/15 9-17 * * *', 31, 12) is False
    assert matches_cron('0,30 8 * * *', 30, 8) is True
    assert matches_cron('0,30 8 * * *', 30, 9) is False
    with pytest.raises(ValueError):
        matches_cron('* *', 0, 0)
