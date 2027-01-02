#!/usr/bin/env python3
"""Investment hub release step, run at deploy after the assets are versioned.

Reads deploy/site-release.json. While "hub_release" is false (the default)
it changes nothing: the live homepage stays exactly as it is.

When Richard approves a release and "hub_release" is set to true in an
approved pull request, this script, in the deploy runner only:

1. moves the former homepage (index.html), unchanged in wording, layout,
   assets and links, to the lenders path (default /lenders/). Only two
   things change: relative asset paths become absolute so they still load
   one folder down, and the canonical link points at the new address;
2. installs the new investment homepage (hub/index.html) at /, and copies
   the other public hub pages (including the missing-offer form) to the
   site root. Admin stays under /hub/, behind the preview password and the
   admin API credentials;
3. appends the redirects below to the site .htaccess;
4. adds the lenders page to sitemap.xml.

Section links such as /#access cannot be redirected by the server (browsers
do not send the part after #), so the new homepage forwards them in the
browser, using FRAGMENT_REDIRECTS (see hub/index.html).

The lenders path lives in one place: deploy/site-release.json.

    python3 scripts/site_release.py                 # apply (deploy)
    python3 scripts/site_release.py --redirects     # print the redirect list
    python3 scripts/site_release.py --root DIR --force-release   # local preview of a release
    python3 scripts/site_release.py --backend-state backend/hub_release.json  # backend deploy

--backend-state writes only the non-secret {"hub_release": true|false} for
the API (app/hub/release.py): released, the public hub API needs no password.
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = Path("deploy") / "site-release.json"
SITE = "https://waterline.ng"

# Public hub pages copied to the site root at release (folder names under hub/).
PUBLIC_HUB_PAGES = ["offers", "offer", "trends", "archive", "learn", "about", "privacy", "terms", "confirm", "preferences",
                    "missing-offer"]
# Never used as the lenders path: existing or reserved site folders.
RESERVED = {"/", "/hub/", "/collections/", "/blog/", "/preview/", "/assets/", "/fee-tracker/", "/admin/",
            "/deploy/", "/backend/", "/docs/", "/data/", "/standards/", "/scripts/"} | {f"/{p}/" for p in PUBLIC_HUB_PAGES}

# Old section links of the former homepage -> the matching section on the
# lenders page. "#access" is the one section on the current homepage; the
# others are sections of earlier versions of it (git history), which no
# longer exist, so they go to the top of the lenders page, or to #access
# where they held the contact details.
FRAGMENT_REDIRECTS = {
    "access": "#access",
    "contact": "#access",
    "email": "#access",
    "investors": "",
    "originators": "",
    "how": "",
    "process": "",
    "platform": "",
    "founders": "",
}

HTACCESS_BEGIN = "# BEGIN investment hub release (scripts/site_release.py)"
HTACCESS_END = "# END investment hub release"
PREVIEW_BLOCK = re.compile(r"<!--preview-only-->.*?<!--/preview-only-->", re.S)
LENDERS_META = re.compile(r'(<meta name="wl-lenders-path" content=")[^"]*(")')


def load_config(root: Path = ROOT) -> dict:
    cfg = json.loads((root / CONFIG).read_text())
    path = cfg.get("lenders_path") or "/lenders/"
    if not re.fullmatch(r"/[a-z0-9-]+(?:/[a-z0-9-]+)*/", path):
        raise SystemExit(f"lenders_path must look like /lenders/ (got {path!r})")
    if path in RESERVED:
        raise SystemExit(f"lenders_path {path!r} is already used by the site")
    return {"hub_release": bool(cfg.get("hub_release")), "lenders_path": path}


def lenders_page(index_html: str, lenders_path: str) -> str:
    """The former homepage at its new address. Wording, layout, assets and
    links are unchanged."""
    html = re.sub(r'(href|src)="assets/', r'\1="/assets/', index_html)
    html = html.replace('<link rel="canonical" href="https://waterline.ng/">',
                        f'<link rel="canonical" href="{SITE}{lenders_path}">')
    return html


def redirect_list(lenders_path: str) -> list[tuple[str, str, str]]:
    """(from, to, how) for every redirect the release adds."""
    rows = [
        ("/waterline.html", lenders_path, "301 (server): the former homepage's original file name"),
        (f"{lenders_path}index.html", lenders_path, "301 (server)"),
        (lenders_path.rstrip("/"), lenders_path, "301 (server): Apache adds the trailing slash"),
    ]
    for frag, target in FRAGMENT_REDIRECTS.items():
        rows.append((f"/#{frag}", f"{lenders_path}{target}", "browser: the new homepage forwards old section links"))
    rows.append(("/index.html#access (and the other section links)", f"{lenders_path}#access",
                 "existing 301 /index.html -> /, then the browser forward above"))
    return rows


def htaccess_block(lenders_path: str) -> str:
    inner = lenders_path.strip("/")
    return "\n".join([
        HTACCESS_BEGIN,
        "# Old addresses of the former homepage go to its new address. / itself is",
        "# not redirected: it is the new investment homepage.",
        f"RewriteRule ^waterline\\.html$ {lenders_path} [R=301,L]",
        f"RewriteCond %{{THE_REQUEST}} \\s/+{re.escape(inner)}/index\\.html[\\s?] [NC]",
        f"RewriteRule ^{re.escape(inner)}/index\\.html$ {lenders_path} [R=301,L]",
        HTACCESS_END,
        "",
    ])


def release_page(html: str, lenders_path: str) -> str:
    html = PREVIEW_BLOCK.sub("", html)
    return LENDERS_META.sub(rf"\g<1>{lenders_path}\g<2>", html)


def add_to_sitemap(xml: str, url: str) -> str:
    if f"<loc>{url}</loc>" in xml:
        return xml
    return xml.replace("</urlset>", f"<url><loc>{url}</loc></url></urlset>", 1)


def apply(root: Path, force_release: bool = False) -> list[str]:
    cfg = load_config(root)
    if not (cfg["hub_release"] or force_release):
        print("Investment hub release is off: the homepage and site are unchanged.")
        return []
    lp = cfg["lenders_path"]
    written = []
    index = root / "index.html"
    lenders_dir = root / lp.strip("/")
    lenders_dir.mkdir(parents=True, exist_ok=True)
    (lenders_dir / "index.html").write_text(lenders_page(index.read_text(), lp))
    written.append(f"{lp}index.html")
    index.write_text(release_page((root / "hub" / "index.html").read_text(), lp))
    written.append("/index.html")
    for page in PUBLIC_HUB_PAGES:
        src = root / "hub" / page / "index.html"
        dest = root / page / "index.html"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(release_page(src.read_text(), lp))
        written.append(f"/{page}/index.html")
    ht = root / ".htaccess"
    current = ht.read_text() if ht.exists() else "RewriteEngine On\n"
    if HTACCESS_BEGIN not in current:
        ht.write_text(current.rstrip("\n") + "\n\n" + htaccess_block(lp))
    sm = root / "sitemap.xml"
    if sm.exists():
        sm.write_text(add_to_sitemap(sm.read_text(), SITE + lp))
    print("Investment hub release applied: " + ", ".join(written))
    return written


def write_backend_state(path: Path, root: Path = ROOT) -> bool:
    """The deployed release state for the backend. Nothing secret."""
    released = load_config(root)["hub_release"]
    path.write_text(json.dumps({"hub_release": released}) + "\n")
    print(f"Investment hub backend release state: hub_release={str(released).lower()}")
    return released


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--redirects", action="store_true", help="print the redirects a release adds")
    ap.add_argument("--force-release", action="store_true", help="apply even if the switch is off (local copies only)")
    ap.add_argument("--backend-state", type=Path, help="write the release state file for the backend and stop")
    args = ap.parse_args(argv)
    if args.backend_state:
        write_backend_state(args.backend_state, args.root)
        return 0
    if args.redirects:
        for frm, to, how in redirect_list(load_config(args.root)["lenders_path"]):
            print(f"{frm} -> {to}  [{how}]")
        return 0
    if args.force_release and args.root.resolve() == ROOT:
        print("--force-release is for a scratch copy of the site, not the repository", file=sys.stderr)
        return 2
    apply(args.root, force_release=args.force_release)
    return 0


if __name__ == "__main__":
    sys.exit(main())
