from pathlib import Path

from upload_limit_check.nginx import NGINX_DEFAULT, parse_nginx

FIX = Path(__file__).parent / "fixtures" / "nginx"
MB = 1024 * 1024


def test_includes_and_sites():
    cfg = parse_nginx(str(FIX / "nginx.conf"))
    assert cfg.http_body_size == 64 * MB
    assert sorted(n for s in cfg.sites for n in s.names) == [
        "blog.example.com",
        "shop.example.com",
        "www.shop.example.com",
    ]
    assert len(cfg.files) == 4


def test_server_and_location_levels():
    cfg = parse_nginx(str(FIX / "nginx.conf"))
    shop = cfg.find_site("shop.example.com")
    assert cfg.effective(shop, None)[0] == 256 * MB
    assert cfg.effective(shop, "/wp-admin/async-upload.php")[0] == 256 * MB
    size, where = cfg.effective(shop, "/wp-json/wp/v2/media")
    assert size == 8 * MB and "location /wp-json/" in where


def test_http_level_fallback():
    cfg = parse_nginx(str(FIX / "nginx.conf"))
    size, where = cfg.effective(cfg.find_site("blog.example.com"), "/")
    assert size == 64 * MB and "http block" in where


def test_default_when_unset():
    cfg = parse_nginx(str(FIX / "bare.conf"))
    assert cfg.effective(cfg.find_site(None), None) == (NGINX_DEFAULT, "nginx default (not set)")


def test_unknown_site_and_wildcard(tmp_path):
    conf = tmp_path / "n.conf"
    conf.write_text(
        "http { server { server_name *.example.org; client_max_body_size 0; "
        'location = /up { client_max_body_size 2g; } location ~* "\\.(jpg|png)$" { client_max_body_size 5m; } } }'
    )
    cfg = parse_nginx(str(conf))
    assert cfg.find_site("nope.test") is None
    site = cfg.find_site("a.example.org")
    assert site is not None
    assert cfg.effective(site, "/up")[0] == 2 * 1024 * MB
    assert cfg.effective(site, "/x/photo.PNG")[0] == 5 * MB
    assert cfg.effective(site, "/other")[0] == -1


def test_comments_and_quotes(tmp_path):
    conf = tmp_path / "n.conf"
    conf.write_text('http {\n  # client_max_body_size 900m;\n  client_max_body_size "20M"; # real\n}\n')
    assert parse_nginx(str(conf)).http_body_size == 20 * MB


def test_top_level_server_file(tmp_path):
    conf = tmp_path / "site.conf"
    conf.write_text("server { server_name a.test; client_max_body_size 10m; }")
    cfg = parse_nginx(str(conf))
    assert cfg.effective(cfg.find_site("a.test"), None)[0] == 10 * MB


def test_include_loop_is_safe(tmp_path):
    a = tmp_path / "a.conf"
    a.write_text(f"include {a};\nhttp {{ client_max_body_size 3m; }}")
    assert parse_nginx(str(a)).http_body_size == 3 * MB
