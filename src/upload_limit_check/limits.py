"""Combine the layers and find the bottleneck."""

from __future__ import annotations

from dataclasses import dataclass, field

from upload_limit_check.nginx import NginxConfig
from upload_limit_check.php import PhpSettings
from upload_limit_check.sizes import UNLIMITED, format_size, parse_size

#: Maximum request body size per Cloudflare plan (proxied traffic), in MB.
CLOUDFLARE_LIMITS_MB = {"free": 100, "pro": 100, "business": 200, "enterprise": 500}


@dataclass
class Layer:
    name: str
    limit: int
    source: str
    fix: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "layer": self.name,
            "bytes": self.limit,
            "human": format_size(self.limit),
            "source": self.source,
            "fix": self.fix,
        }


@dataclass
class Report:
    layers: list[Layer]
    effective: int
    bottleneck: list[Layer]
    notes: list[str] = field(default_factory=list)
    wanted: int | None = None

    @property
    def ok(self) -> bool:
        return self.wanted is None or self.effective == UNLIMITED or self.effective >= self.wanted

    def to_dict(self) -> dict[str, object]:
        return {
            "effective_bytes": self.effective,
            "effective": format_size(self.effective),
            "bottleneck": [b.name for b in self.bottleneck],
            "wanted": format_size(self.wanted) if self.wanted is not None else None,
            "ok": self.ok,
            "layers": [layer.to_dict() for layer in self.layers],
            "notes": self.notes,
        }


def _min(values: list[int]) -> int:
    real = [v for v in values if v != UNLIMITED]
    return min(real) if real else UNLIMITED


def evaluate(
    *,
    nginx: NginxConfig | None = None,
    server: str | None = None,
    location: str | None = None,
    php: PhpSettings | None = None,
    cloudflare: str | None = None,
    want: str | None = None,
) -> Report:
    layers: list[Layer] = []
    notes: list[str] = []
    wanted = parse_size(want, zero_unlimited=False) if want else None
    target = format_size(wanted) if wanted else "128M"
    target_ini = target.replace(" MB", "M").replace(" GB", "G").replace(" KB", "K")

    if nginx is not None:
        site = nginx.find_site(server)
        if server and site is None:
            notes.append(f"No nginx server block has server_name {server}; using http-level settings.")
        size, src = nginx.effective(site, location)
        layers.append(
            Layer(
                "nginx client_max_body_size",
                size,
                src,
                f"client_max_body_size {target_ini.lower()}; in the block named under 'Set in' "
                "(or the server block), then nginx -t && systemctl reload nginx",
            )
        )
        if len(nginx.sites) > 1 and server is None:
            notes.append(
                f"{len(nginx.sites)} server blocks found; checked the first "
                f"({', '.join(nginx.sites[0].names) or '_'}). "
                "Use --server to pick another."
            )
    if php is not None:
        if php.get("file_uploads")[0].lower() in ("off", "0", "false"):
            notes.append("file_uploads is Off: PHP rejects every upload.")
            layers.append(Layer("PHP file_uploads", 0, php.get("file_uploads")[1], "file_uploads = On"))
        up, up_src = php.size("upload_max_filesize")
        post, post_src = php.size("post_max_size")
        layers.append(Layer("PHP upload_max_filesize", up, up_src, f"upload_max_filesize = {target_ini}"))
        layers.append(
            Layer(
                "PHP post_max_size",
                post,
                post_src,
                f"post_max_size = {target_ini} or more (the whole form, not just the file)",
            )
        )
        if up != UNLIMITED and post != UNLIMITED and post < up:
            notes.append("post_max_size is smaller than upload_max_filesize, so the real file limit is post_max_size.")
        mem, _ = php.size("memory_limit")
        if mem != UNLIMITED and post != UNLIMITED and mem < post:
            notes.append(
                f"memory_limit ({format_size(mem)}) is below post_max_size ({format_size(post)}): "
                "image resizing or import plugins may run out of memory on large files."
            )
        met, met_src = php.get("max_execution_time")
        try:
            if 0 < int(met) < 60:
                notes.append(
                    f"max_execution_time is {met}s ({met_src}): processing big uploads may time out; 120-300 is common."
                )
        except ValueError:
            pass
    if cloudflare:
        plan = cloudflare.lower()
        if plan not in CLOUDFLARE_LIMITS_MB:
            raise ValueError(f"unknown Cloudflare plan {cloudflare!r}; use one of {', '.join(CLOUDFLARE_LIMITS_MB)}")
        mb = CLOUDFLARE_LIMITS_MB[plan]
        layers.append(
            Layer(
                f"Cloudflare {plan} plan",
                mb * 1024 * 1024,
                "plan limit for proxied requests (cannot be raised on this plan)",
                "upload larger files through a DNS-only (grey cloud) hostname, in chunks, "
                "or straight to object storage",
            )
        )
    effective = _min([layer.limit for layer in layers])
    bottleneck = [layer for layer in layers if layer.limit == effective and effective != UNLIMITED]
    return Report(layers, effective, bottleneck, notes, wanted)
