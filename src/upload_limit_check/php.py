"""Read upload-related PHP settings from php.ini, PHP-FPM pools and `php -i` output."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from upload_limit_check.sizes import parse_size

KEYS = ("upload_max_filesize", "post_max_size", "memory_limit", "max_execution_time", "max_input_time", "file_uploads")
PHP_DEFAULTS = {
    "upload_max_filesize": "2M",
    "post_max_size": "8M",
    "memory_limit": "128M",
    "max_execution_time": "30",
    "max_input_time": "-1",
    "file_uploads": "On",
}


@dataclass
class PhpSettings:
    values: dict[str, str] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)

    def merge(self, other: PhpSettings) -> PhpSettings:
        """Settings from ``other`` override this one (a pool overrides php.ini)."""
        merged = PhpSettings(dict(self.values), dict(self.sources))
        merged.values.update(other.values)
        merged.sources.update(other.sources)
        return merged

    def get(self, key: str) -> tuple[str, str]:
        if key in self.values:
            return self.values[key], self.sources[key]
        return PHP_DEFAULTS[key], "PHP default (not set)"

    def size(self, key: str) -> tuple[int, str]:
        value, source = self.get(key)
        zero_unlimited = key == "post_max_size"
        return parse_size(value, zero_unlimited=zero_unlimited), f"{key}={value} ({source})"


def _clean(value: str) -> str:
    value = value.split(";", 1)[0].strip()
    return value.strip("\"'")


def parse_php_ini(path: str) -> PhpSettings:
    s = PhpSettings()
    with open(path, encoding="utf-8", errors="replace") as fh:
        for n, line in enumerate(fh, 1):
            line = line.strip()
            if not line or line.startswith((";", "#", "[")) or "=" not in line:
                continue
            key, value = (p.strip() for p in line.split("=", 1))
            if key in KEYS:
                s.values[key] = _clean(value)
                s.sources[key] = f"{path}:{n}"
    return s


_POOL_RE = re.compile(r"^(php_admin_value|php_value|php_admin_flag|php_flag)\[(\w+)\]\s*=\s*(.+)$")


def parse_fpm_pool(path: str) -> PhpSettings:
    """``php_admin_value[upload_max_filesize] = 64M`` lines in a PHP-FPM pool file."""
    s = PhpSettings()
    admin: set[str] = set()
    with open(path, encoding="utf-8", errors="replace") as fh:
        for n, line in enumerate(fh, 1):
            m = _POOL_RE.match(line.strip())
            if not m or m.group(2) not in KEYS:
                continue
            kind, key, value = m.groups()
            if key in admin and not kind.startswith("php_admin"):
                continue  # php_admin_* cannot be overridden by php_value
            if kind.startswith("php_admin"):
                admin.add(key)
            s.values[key] = _clean(value)
            s.sources[key] = f"{path}:{n} ({kind})"
    return s


def parse_php_info(text: str, source: str = "php -i") -> PhpSettings:
    """Parse ``php -i`` text (``key => local => master``); the local value wins."""
    s = PhpSettings()
    for line in text.splitlines():
        parts = [p.strip() for p in line.split("=>")]
        if len(parts) >= 2 and parts[0] in KEYS:
            value = parts[1]
            if value.lower() == "no value":
                continue
            s.values[parts[0]] = value
            s.sources[parts[0]] = source
    return s
