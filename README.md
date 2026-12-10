# upload-limit-check

[![CI](https://github.com/saizul/upload-limit-check/actions/workflows/ci.yml/badge.svg)](https://github.com/saizul/upload-limit-check/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/saizul/upload-limit-check)](https://github.com/saizul/upload-limit-check/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)

**Why does my upload still fail after I raised `upload_max_filesize`?** Because a file has to pass
every layer between the browser and PHP, and the smallest limit wins:

```
browser -> Cloudflare (plan limit) -> nginx client_max_body_size -> PHP post_max_size -> PHP upload_max_filesize
```

`upload-limit-check` reads your real config files, finds the value in effect at every layer and
tells you which one is the bottleneck, where it is set (file and line) and how to raise it. It
explains these errors:

- `413 Request Entity Too Large` (nginx or Cloudflare)
- WordPress: *The uploaded file exceeds the upload_max_filesize directive in php.ini*
- WordPress: *Post-processing of the image failed* / HTTP error on large uploads
- Uploads that silently arrive empty because `post_max_size` is smaller than the file

What it understands:

- **nginx**: `client_max_body_size` at `http`, `server` and `location` level (prefix, exact `=`
  and regex `~`/`~*` locations), `include` globs, comments, the 1m default
- **PHP**: `php.ini` and `conf.d` files, PHP-FPM pool files (`php_admin_value[...]` beats
  `php_value[...]`), saved `php -i` output; `upload_max_filesize`, `post_max_size`,
  `memory_limit`, `max_execution_time`, `file_uploads`
- **Cloudflare**: request body limit per plan for proxied traffic (Free and Pro 100 MB,
  Business 200 MB, Enterprise 500 MB by default)

Standard library only. Read-only: it never edits a config file.

## Install

```bash
pip install git+https://github.com/saizul/upload-limit-check.git
```

## Usage

On the server (Ubuntu/Debian paths shown; adjust the PHP version):

```bash
upload-limit-check \
  --nginx /etc/nginx/nginx.conf --server example.com \
  --php-ini /etc/php/8.3/fpm/php.ini \
  --fpm-pool /etc/php/8.3/fpm/pool.d/www.conf \
  --cloudflare free --want 256M
```

| Option | Meaning |
|---|---|
| `--nginx FILE` | main nginx config; `include` lines are followed |
| `--server NAME` | which `server_name` to check (default: the first server block) |
| `--location PATH` | request path, e.g. `/wp-admin/async-upload.php` or `/wp-json/wp/v2/media` |
| `--php-ini FILE` | php.ini or a conf.d `.ini` file; repeat in load order |
| `--fpm-pool FILE` | PHP-FPM pool file; its values override php.ini |
| `--php-info FILE\|-` | saved `php -i` output, or `-` to read it from stdin |
| `--run-php` | run `php -i` here (these are CLI values, which can differ from PHP-FPM) |
| `--cloudflare PLAN` | `free`, `pro`, `business` or `enterprise` |
| `--want SIZE` | the size you need; exit code 1 if the effective limit is lower |
| `--json` | JSON output |

Exit codes: `0` ok, `1` effective limit below `--want`, `2` usage or read error.

Tip: the PHP values that matter are the ones PHP-FPM uses, not the CLI. Pass the `fpm/php.ini`
and the pool file, or save a `phpinfo()` page's text and pass it with `--php-info`.

## Example

Real output from the sample configs in `tests/fixtures/` (invented sites).

nginx allows 256 MB, but `post_max_size` in php.ini is only 64 MB:

```text
$ upload-limit-check --nginx tests/fixtures/nginx/nginx.conf --server shop.example.com --php-ini tests/fixtures/php/php.ini --want 100M
Layer                       Limit   Set in
--------------------------  ------  ------
nginx client_max_body_size  256 MB  server shop.example.com (tests/fixtures/nginx/sites-enabled/shop.example.conf:6)
PHP upload_max_filesize     128 MB  upload_max_filesize=128M (tests/fixtures/php/php.ini:3)
PHP post_max_size           64 MB   post_max_size=64M (tests/fixtures/php/php.ini:5)

Effective upload limit: 64 MB
Bottleneck: PHP post_max_size
Needed: 100 MB -> TOO SMALL

Notes:
  - post_max_size is smaller than upload_max_filesize, so the real file limit is post_max_size.
  - max_execution_time is 30s (tests/fixtures/php/php.ini:7): processing big uploads may time out; 120-300 is common.

To raise it:
  - PHP post_max_size: post_max_size = 100M or more (the whole form, not just the file)
  - then restart PHP-FPM, e.g. systemctl restart php8.3-fpm
```

The PHP-FPM pool raises PHP to 512 MB, and now Cloudflare's Free plan is the limit:

```text
$ upload-limit-check --nginx tests/fixtures/nginx/nginx.conf --server shop.example.com --php-ini tests/fixtures/php/php.ini --fpm-pool tests/fixtures/php/www.conf --cloudflare free --want 200M
Layer                       Limit   Set in
--------------------------  ------  ------
nginx client_max_body_size  256 MB  server shop.example.com (tests/fixtures/nginx/sites-enabled/shop.example.conf:6)
PHP upload_max_filesize     512 MB  upload_max_filesize=512M (tests/fixtures/php/www.conf:6 (php_admin_value))
PHP post_max_size           512 MB  post_max_size=512M (tests/fixtures/php/www.conf:7 (php_admin_value))
Cloudflare free plan        100 MB  plan limit for proxied requests (cannot be raised on this plan)

Effective upload limit: 100 MB
Bottleneck: Cloudflare free plan
Needed: 200 MB -> TOO SMALL

To raise it:
  - Cloudflare free plan: upload larger files through a DNS-only (grey cloud) hostname, in chunks, or straight to object storage
```

A `location` block can lower the limit for one path (here the WordPress REST API):

```bash
upload-limit-check --nginx tests/fixtures/nginx/nginx.conf --server shop.example.com --location /wp-json/wp/v2/media --json
```

```json
{
  "effective_bytes": 8388608,
  "effective": "8 MB",
  "bottleneck": ["nginx client_max_body_size"],
  "ok": true,
  "layers": [
    {
      "layer": "nginx client_max_body_size",
      "bytes": 8388608,
      "human": "8 MB",
      "source": "location /wp-json/ (tests/fixtures/nginx/sites-enabled/shop.example.conf:13)"
    }
  ]
}
```

(shortened)

## Fixing each layer

| Layer | Where | After the change |
|---|---|---|
| nginx | `client_max_body_size 256m;` in `http`, `server` or `location` | `nginx -t && systemctl reload nginx` |
| PHP | `upload_max_filesize` and `post_max_size` (post at least as big) in the FPM `php.ini` or the pool as `php_admin_value[...]` | `systemctl restart php8.3-fpm` |
| Cloudflare | cannot be raised per plan | DNS-only upload host, chunked uploads, or direct-to-storage uploads |
| Control panels | CloudPanel, cPanel and Plesk keep PHP settings per site; change them in the panel so they are not overwritten | panel restarts PHP |

## Licence

MIT, see [LICENSE](LICENSE). Made by [Saizul Amin](https://saizul.com/).
