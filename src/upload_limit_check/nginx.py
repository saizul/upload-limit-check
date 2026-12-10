"""Read client_max_body_size from nginx configuration (http, server and location levels)."""

from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass, field

from upload_limit_check.sizes import parse_size

NGINX_DEFAULT = 1024 * 1024  # 1m when client_max_body_size is not set anywhere


@dataclass
class NginxLocation:
    path: str
    body_size: int | None = None
    source: str = ""


@dataclass
class NginxSite:
    names: list[str]
    listen: list[str] = field(default_factory=list)
    body_size: int | None = None
    source: str = ""
    locations: list[NginxLocation] = field(default_factory=list)


@dataclass
class NginxConfig:
    http_body_size: int | None = None
    http_source: str = ""
    sites: list[NginxSite] = field(default_factory=list)
    files: list[str] = field(default_factory=list)

    def find_site(self, name: str | None) -> NginxSite | None:
        if not self.sites:
            return None
        if name is None:
            return self.sites[0]
        for site in self.sites:
            if name in site.names:
                return site
        for site in self.sites:
            if any(n.startswith("*.") and name.endswith(n[1:]) for n in site.names):
                return site
        return None

    def effective(self, site: NginxSite | None, location: str | None) -> tuple[int, str]:
        """Return (bytes, where it was set) for a request to ``location`` on ``site``."""
        if site is not None:
            if location:
                best: NginxLocation | None = None
                for loc in site.locations:
                    if loc.body_size is None:
                        continue
                    p = loc.path
                    if p.startswith("= "):
                        if p[2:] == location:
                            best = loc
                            break
                        continue
                    if p.startswith("~"):
                        pattern = p.lstrip("~*").strip().strip("\"'")
                        flags = re.IGNORECASE if p.startswith("~*") else 0
                        try:
                            if re.search(pattern, location, flags):
                                best = loc
                                break
                        except re.error:
                            continue
                        continue
                    prefix = p.removeprefix("^~ ").strip()
                    if location.startswith(prefix) and (best is None or len(prefix) > len(best.path)):
                        best = loc
                if best is not None and best.body_size is not None:
                    return best.body_size, f"location {best.path} ({best.source})"
            if site.body_size is not None:
                return site.body_size, f"server {site.names[0] if site.names else '_'} ({site.source})"
        if self.http_body_size is not None:
            return self.http_body_size, f"http block ({self.http_source})"
        return NGINX_DEFAULT, "nginx default (not set)"


_TOKEN_RE = re.compile(r"""("[^"]*"|'[^']*'|[{};]|[^\s{};]+)""")


def _strip_comments(text: str) -> str:
    out = []
    for line in text.splitlines():
        result, quote = [], ""
        for ch in line:
            if quote:
                result.append(ch)
                if ch == quote:
                    quote = ""
            elif ch in "\"'":
                quote = ch
                result.append(ch)
            elif ch == "#":
                break
            else:
                result.append(ch)
        out.append("".join(result))
    return "\n".join(out)


def _tokens(path: str, seen: set[str], files: list[str]) -> list[tuple[str, str]]:
    """Tokens of ``path`` with ``include`` directives expanded. Each token carries 'file:line'."""
    real = os.path.realpath(path)
    if real in seen:
        return []
    seen.add(real)
    files.append(path)
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = _strip_comments(fh.read())
    toks: list[tuple[str, str]] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for m in _TOKEN_RE.finditer(line):
            toks.append((m.group(1), f"{path}:{lineno}"))
    out: list[tuple[str, str]] = []
    i = 0
    base = os.path.dirname(path)
    while i < len(toks):
        tok, where = toks[i]
        if tok == "include" and i + 2 < len(toks) and toks[i + 2][0] == ";":
            pattern = toks[i + 1][0].strip("\"'")
            if not os.path.isabs(pattern):
                pattern = os.path.join(base, pattern)
            for inc in sorted(glob.glob(pattern)):
                if os.path.isfile(inc):
                    out.extend(_tokens(inc, seen, files))
            i += 3
            continue
        out.append((tok, where))
        i += 1
    return out


def parse_nginx(path: str) -> NginxConfig:
    """Parse an nginx config file (following ``include``) into http, server and location limits."""
    files: list[str] = []
    toks = _tokens(path, set(), files)
    cfg = NginxConfig(files=files)
    stack: list[str] = []  # block names
    site: NginxSite | None = None
    loc: NginxLocation | None = None
    stmt: list[tuple[str, str]] = []
    for tok, where in toks:
        if tok == "{":
            words = [t for t, _ in stmt]
            name = words[0] if words else ""
            stack.append(name)
            if name == "server" and "http" in stack[:-1]:
                site = NginxSite(names=[])
                cfg.sites.append(site)
            elif name == "server" and not stack[:-1]:
                site = NginxSite(names=[])  # server block in a sites-enabled file included at top level
                cfg.sites.append(site)
            elif name == "location" and site is not None:
                loc = NginxLocation(path=" ".join(words[1:]))
                site.locations.append(loc)
            stmt = []
        elif tok == "}":
            if stack:
                closed = stack.pop()
                if closed == "location":
                    loc = None
                elif closed == "server":
                    site = None
            stmt = []
        elif tok == ";":
            words = [t.strip("\"'") for t, _ in stmt]
            if words:
                _apply(cfg, stack, site, loc, words, stmt[0][1])
            stmt = []
        else:
            stmt.append((tok, where))
    return cfg


def _apply(
    cfg: NginxConfig,
    stack: list[str],
    site: NginxSite | None,
    loc: NginxLocation | None,
    words: list[str],
    where: str,
) -> None:
    key = words[0]
    if key == "server_name" and site is not None and stack and stack[-1] == "server":
        site.names.extend(words[1:])
    elif key == "listen" and site is not None and stack and stack[-1] == "server":
        site.listen.append(" ".join(words[1:]))
    elif key == "client_max_body_size" and len(words) > 1:
        size = parse_size(words[1])
        if loc is not None and stack and stack[-1] == "location":
            loc.body_size, loc.source = size, where
        elif site is not None and stack and stack[-1] == "server":
            site.body_size, site.source = size, where
        elif "http" in stack or not stack:
            cfg.http_body_size, cfg.http_source = size, where
