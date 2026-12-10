import io
import json
from pathlib import Path

import pytest

from upload_limit_check.cli import main
from upload_limit_check.limits import evaluate

FIX = Path(__file__).parent / "fixtures"
NGINX = str(FIX / "nginx" / "nginx.conf")
INI = str(FIX / "php" / "php.ini")
POOL = str(FIX / "php" / "www.conf")


def test_php_post_max_is_bottleneck(capsys):
    code = main(["--nginx", NGINX, "--server", "shop.example.com", "--php-ini", INI, "--want", "100M"])
    out = capsys.readouterr().out
    assert code == 1
    assert "Effective upload limit: 64 MB" in out
    assert "Bottleneck: PHP post_max_size" in out
    assert "post_max_size is smaller than upload_max_filesize" in out
    assert "systemctl restart php8.3-fpm" in out


def test_pool_fixes_php_then_cloudflare_limits(capsys):
    args = ["--nginx", NGINX, "--server", "shop.example.com", "--php-ini", INI, "--fpm-pool", POOL]
    assert main([*args, "--cloudflare", "free", "--want", "200M"]) == 1
    out = capsys.readouterr().out
    assert "Bottleneck: Cloudflare free plan" in out
    assert main([*args, "--want", "200M"]) == 0


def test_location_override(capsys):
    main(["--nginx", NGINX, "--server", "shop.example.com", "--location", "/wp-json/wp/v2/media", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["effective"] == "8 MB" and data["bottleneck"] == ["nginx client_max_body_size"]


def test_multiple_sites_note_and_unknown_server(capsys):
    main(["--nginx", NGINX])
    assert "server blocks found" in capsys.readouterr().out
    main(["--nginx", NGINX, "--server", "nope.test"])
    assert "No nginx server block" in capsys.readouterr().out


def test_php_info_stdin(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO((FIX / "php" / "php-i.txt").read_text()))
    assert main(["--php-info", "-", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["effective"] == "2 MB"


def test_usage_errors(capsys):
    assert main([]) == 2
    assert main(["--nginx", "/does/not/exist.conf"]) == 2


def test_notes_memory_and_time(tmp_path, capsys):
    ini = tmp_path / "p.ini"
    ini.write_text("upload_max_filesize=300M\npost_max_size=300M\nmemory_limit=128M\nmax_execution_time=30\n")
    main(["--php-ini", str(ini)])
    out = capsys.readouterr().out
    assert "memory_limit (128 MB) is below post_max_size" in out
    assert "max_execution_time is 30s" in out


def test_file_uploads_off(tmp_path, capsys):
    ini = tmp_path / "p.ini"
    ini.write_text("file_uploads = Off\n")
    main(["--php-ini", str(ini)])
    out = capsys.readouterr().out
    assert "file_uploads is Off" in out and "Effective upload limit: 0 B" in out


def test_evaluate_unknown_plan():
    with pytest.raises(ValueError):
        evaluate(cloudflare="gold")


def test_version(capsys):
    with pytest.raises(SystemExit):
        main(["--version"])
    assert "0.1.0" in capsys.readouterr().out
