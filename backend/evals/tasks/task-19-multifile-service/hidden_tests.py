import pytest
from pkg_service.repo import UserRepo
from pkg_service.service import UserService

def test_service_validation():
    svc = UserService(UserRepo())
    assert svc.create_user(' Alice ') == 'alice'
    with pytest.raises(ValueError):
        svc.create_user('ALICE')
    with pytest.raises(ValueError):
        svc.create_user('   ')
