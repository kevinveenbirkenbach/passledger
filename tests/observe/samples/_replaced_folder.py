import pathlib

ROOT = pathlib.Path(__file__).parents[1]


def test_step():
    (ROOT / "build/d").mkdir(parents=True)
    assert (ROOT / "data/a.yml").read_text()
    assert (ROOT / "build/d/../../data/b.yml").read_text()
    (ROOT / "build/d").rmdir()
    (ROOT / "build/d").symlink_to("../lib/deep/er")
