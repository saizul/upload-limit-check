"""Size strings as nginx and PHP write them."""

from __future__ import annotations

import re

UNLIMITED = -1
_UNITS = {"": 1, "k": 1024, "m": 1024**2, "g": 1024**3}
_SIZE_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*([kKmMgG]?)[bB]?\s*$")


def parse_size(value: str, *, zero_unlimited: bool = True) -> int:
    """Parse ``64M``, ``1g``, ``512k`` or ``1048576`` to bytes.

    ``0`` means unlimited for nginx ``client_max_body_size`` and PHP ``post_max_size``;
    ``-1`` means unlimited for PHP ``memory_limit``. Both return :data:`UNLIMITED`.
    """
    m = _SIZE_RE.match(value.strip().strip("\"'"))
    if not m:
        raise ValueError(f"not a size: {value!r}")
    number, unit = float(m.group(1)), m.group(2).lower()
    if number < 0 or (number == 0 and zero_unlimited):
        return UNLIMITED
    return int(number * _UNITS[unit])


def format_size(n: int) -> str:
    """Human-readable size: 104857600 -> '100 MB'. Uses 1024 steps like nginx and PHP."""
    if n == UNLIMITED:
        return "unlimited"
    for unit, factor in (("GB", 1024**3), ("MB", 1024**2), ("KB", 1024)):
        if n >= factor:
            value = n / factor
            return f"{value:.0f} {unit}" if value == int(value) else f"{value:.1f} {unit}"
    return f"{n} B"
