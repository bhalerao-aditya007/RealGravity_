from .repo import UserRepo

class UserService:
    def __init__(self, repo: UserRepo) -> None:
        self.repo = repo
    def create_user(self, name: str) -> str:
        self.repo.add(name)
        return name
