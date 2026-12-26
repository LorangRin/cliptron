import pytest

from app.filenames import resolve_inside, sanitize_title, unique_path


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("A normal title", "A normal title"),
        ("../../etc/passwd", "etc passwd"),
        ("a/b\\c:d*e?f", "a b c d e f"),
        (".hidden", "hidden"),
        ("trailing dots...", "trailing dots"),
        ("line\nbreak\x00\x1b[0m", "line break [0m"),
        ("file\u202egpj.exe", "file gpj.exe"),
        ("CON", "_CON"),
        ("com1.txt", "_com1.txt"),
        ("វីដេអូ ខ្មែរ 日本語", "វីដេអូ ខ្មែរ 日本語"),
        ("///", "video"),
        ("", "video"),
    ],
)
def test_sanitize_title(title, expected):
    assert sanitize_title(title) == expected


def test_long_titles_are_cut_between_characters():
    result = sanitize_title("語" * 200)
    assert len(result.encode()) <= 180
    assert set(result) == {"語"}


def test_unique_path(tmp_path):
    first = unique_path(tmp_path, "clip", "mp4")
    first.touch()
    second = unique_path(tmp_path, "clip", "mp4")
    assert (first.name, second.name) == ("clip.mp4", "clip (1).mp4")


@pytest.mark.parametrize("name", ["", "..", "../x", "/etc/passwd", "a/b", "a\\b", ".env", "a\0"])
def test_resolve_inside_rejects_escapes(tmp_path, name):
    assert resolve_inside(tmp_path, name) is None


def test_resolve_inside_rejects_symlinks_out(tmp_path):
    (tmp_path / "link").symlink_to("/etc/passwd")
    assert resolve_inside(tmp_path, "link") is None
    assert resolve_inside(tmp_path, "clip.mp4") == tmp_path.resolve() / "clip.mp4"
