from pathlib import Path

from upload_limit_check.php import parse_fpm_pool, parse_php_info, parse_php_ini

FIX = Path(__file__).parent / "fixtures" / "php"
MB = 1024 * 1024


def test_php_ini():
    s = parse_php_ini(str(FIX / "php.ini"))
    assert s.values["upload_max_filesize"] == "128M"
    assert s.size("post_max_size")[0] == 64 * MB
    assert s.sources["memory_limit"].endswith("php.ini:6")


def test_defaults():
    s = parse_php_ini(str(FIX / "www.conf"))  # no ini keys in a pool file
    value, src = s.get("upload_max_filesize")
    assert value == "2M" and "default" in src


def test_pool_admin_value_wins_over_php_value():
    s = parse_fpm_pool(str(FIX / "www.conf"))
    assert s.values["upload_max_filesize"] == "512M"
    assert "php_admin_value" in s.sources["upload_max_filesize"]


def test_pool_overrides_ini():
    s = parse_php_ini(str(FIX / "php.ini")).merge(parse_fpm_pool(str(FIX / "www.conf")))
    assert s.size("post_max_size")[0] == 512 * MB
    assert s.get("max_execution_time")[0] == "300"


def test_php_info():
    s = parse_php_info((FIX / "php-i.txt").read_text())
    assert s.values["upload_max_filesize"] == "2M"
    assert s.size("memory_limit")[0] == -1


def test_php_info_no_value():
    assert parse_php_info("memory_limit => no value => no value").values == {}
