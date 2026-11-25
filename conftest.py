import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))


import pytest


@pytest.fixture(autouse=True)
def _git_identity(monkeypatch):
    """A name and address for the commits the tests make in their own
    temporary repositories. Without them `git commit` refuses on a machine
    with no global identity, and the commit tests fail for a reason that has
    nothing to do with the code."""
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "Tests")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "tests@example.invalid")
