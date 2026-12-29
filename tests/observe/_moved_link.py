import pathlib

ROOT = pathlib.Path(__file__).parents[1]


def test_link():
    (ROOT / "build/out").unlink()
    (ROOT / "build/out").symlink_to("../other")
    assert (ROOT / "report.yml").read_text()
