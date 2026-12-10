import pytest

from upload_limit_check.sizes import UNLIMITED, format_size, parse_size


@pytest.mark.parametrize(
    ("text", "expected"),
    [("1m", 1048576), ("64M", 67108864), ("1g", 1073741824), ("512k", 524288), ("100", 100), ("1.5M", 1572864)],
)
def test_parse(text, expected):
    assert parse_size(text) == expected


def test_unlimited():
    assert parse_size("0") == UNLIMITED
    assert parse_size("-1", zero_unlimited=False) == UNLIMITED
    assert parse_size("0", zero_unlimited=False) == 0


def test_bad():
    with pytest.raises(ValueError):
        parse_size("lots")


def test_format():
    assert format_size(104857600) == "100 MB"
    assert format_size(1572864) == "1.5 MB"
    assert format_size(UNLIMITED) == "unlimited"
    assert format_size(10) == "10 B"
    assert format_size(2048) == "2 KB"
    assert format_size(1073741824) == "1 GB"
