# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-12-10

### Added

- nginx parser for `client_max_body_size` at http, server and location level with `include` globs, exact/prefix/regex locations and the 1m default
- PHP settings from php.ini, PHP-FPM pools (`php_admin_value` precedence) and `php -i` output
- Cloudflare plan request body limits
- Effective limit, bottleneck layer with file and line, notes (post_max_size below upload_max_filesize, low memory_limit, short max_execution_time, file_uploads Off) and fix hints
- Text and JSON output, `--want` with exit code 1 when the limit is too small
