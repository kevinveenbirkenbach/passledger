import pathlib

import pytest

ROOT = pathlib.Path(__file__).parents[1]


@pytest.fixture
def step():
    folder = ROOT / "build/d"
    folder.mkdir(parents=True)
    assert (ROOT / "data/a.yml").read_text()
    yield folder / "../../data"
    folder.rmdir()
    folder.symlink_to("../lib/deep/er")


def test_link_after_the_step(step):
    assert (step / "pointer.yml").read_text()


def test_link_before_the_step(tmp_path):
    folder = ROOT / "build/e"
    folder.mkdir(parents=True, exist_ok=True)
    (tmp_path / "alias").symlink_to(ROOT)
    assert (tmp_path / "alias/build/e/../../data/c.yml").read_text()
    folder.rmdir()
    folder.symlink_to("../lib/deep/er")
