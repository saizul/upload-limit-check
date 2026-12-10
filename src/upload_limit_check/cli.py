"""Command line interface."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from upload_limit_check import __version__
from upload_limit_check.limits import CLOUDFLARE_LIMITS_MB, Report, evaluate
from upload_limit_check.nginx import parse_nginx
from upload_limit_check.php import PhpSettings, parse_fpm_pool, parse_php_info, parse_php_ini
from upload_limit_check.sizes import format_size

EXIT_OK, EXIT_TOO_SMALL, EXIT_USAGE = 0, 1, 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="upload-limit-check",
        description="Find the real maximum upload size across nginx, PHP, PHP-FPM and Cloudflare, and which layer "
        "is the bottleneck (the cause of '413 Request Entity Too Large' and 'exceeds upload_max_filesize').",
        epilog="Exit codes: 0 = ok (or no --want), 1 = effective limit below --want, 2 = usage or read error.",
    )
    p.add_argument("--nginx", metavar="FILE", help="nginx config to read, e.g. /etc/nginx/nginx.conf (follows include)")
    p.add_argument("--server", metavar="NAME", help="server_name to check (default: the first server block)")
    p.add_argument("--location", metavar="PATH", help="request path, e.g. /wp-admin/async-upload.php")
    p.add_argument("--php-ini", metavar="FILE", action="append", default=[], help="php.ini or conf.d file (repeat)")
    p.add_argument("--fpm-pool", metavar="FILE", help="PHP-FPM pool file, e.g. /etc/php/8.3/fpm/pool.d/www.conf")
    p.add_argument("--php-info", metavar="FILE", help="saved `php -i` output, or '-' for stdin")
    p.add_argument("--run-php", action="store_true", help="run `php -i` on this machine (CLI values, not FPM)")
    p.add_argument("--cloudflare", choices=sorted(CLOUDFLARE_LIMITS_MB), help="Cloudflare plan in front of the site")
    p.add_argument("--want", metavar="SIZE", help="size you need, e.g. 256M; exit 1 if the limit is lower")
    p.add_argument("--json", action="store_true", help="print JSON")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def render(report: Report) -> str:
    rows = [(layer.name, format_size(layer.limit), layer.source) for layer in report.layers]
    w1 = max([len(r[0]) for r in rows] + [5])
    w2 = max([len(r[1]) for r in rows] + [5])
    lines = [f"{'Layer':<{w1}}  {'Limit':<{w2}}  Set in", f"{'-' * w1}  {'-' * w2}  {'-' * 6}"]
    lines += [f"{a:<{w1}}  {b:<{w2}}  {c}" for a, b, c in rows]
    lines.append("")
    lines.append(f"Effective upload limit: {format_size(report.effective)}")
    if report.bottleneck:
        lines.append("Bottleneck: " + ", ".join(b.name for b in report.bottleneck))
    if report.wanted is not None:
        verdict = "OK" if report.ok else "TOO SMALL"
        lines.append(f"Needed: {format_size(report.wanted)} -> {verdict}")
    if report.notes:
        lines.append("")
        lines.append("Notes:")
        lines += [f"  - {n}" for n in report.notes]
    fixes = [layer for layer in report.layers if report.wanted is not None and 0 <= layer.limit < report.wanted]
    if not fixes and report.wanted is None:
        fixes = report.bottleneck
    if fixes:
        lines.append("")
        lines.append("To raise it:")
        lines += [f"  - {layer.name}: {layer.fix}" for layer in fixes]
        if any(layer.name.startswith("PHP") for layer in fixes):
            lines.append("  - then restart PHP-FPM, e.g. systemctl restart php8.3-fpm")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not (args.nginx or args.php_ini or args.fpm_pool or args.php_info or args.run_php or args.cloudflare):
        print(
            "give at least one of --nginx, --php-ini, --fpm-pool, --php-info, --run-php, --cloudflare", file=sys.stderr
        )
        return EXIT_USAGE
    try:
        nginx = parse_nginx(args.nginx) if args.nginx else None
        php: PhpSettings | None = None
        sources: list[PhpSettings] = []
        if args.php_info:
            text = sys.stdin.read() if args.php_info == "-" else Path(args.php_info).read_text(encoding="utf-8")
            sources.append(parse_php_info(text, "php -i" if args.php_info == "-" else args.php_info))
        if args.run_php:
            exe = shutil.which("php")
            if not exe:
                print("php not found on PATH", file=sys.stderr)
                return EXIT_USAGE
            out = subprocess.run([exe, "-i"], capture_output=True, text=True, check=False, timeout=30).stdout
            sources.append(parse_php_info(out, "php -i (CLI)"))
        sources += [parse_php_ini(path) for path in args.php_ini]
        if args.fpm_pool:
            sources.append(parse_fpm_pool(args.fpm_pool))
        for s in sources:
            php = s if php is None else php.merge(s)
        report = evaluate(
            nginx=nginx,
            server=args.server,
            location=args.location,
            php=php,
            cloudflare=args.cloudflare,
            want=args.want,
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    print(json.dumps(report.to_dict(), indent=2) if args.json else render(report))
    return EXIT_OK if report.ok else EXIT_TOO_SMALL
