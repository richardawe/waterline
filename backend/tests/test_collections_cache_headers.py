"""Static checks for Cache-Control on the /collections/ static pages.

collections/.htaccess sends ``no-cache`` for every index.html (private token
pages, the client app, ops). Only the public marketing pages override it with a
short public cache, via their own small .htaccess. These tests stop a private
folder from accidentally picking up the public cache.
"""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
COLLECTIONS = ROOT / "collections"

PUBLIC_CACHE = 'Header set Cache-Control "public, max-age=600"'
PUBLIC_DIRS = ["estates", "schools", "recovery-cost", "privacy", "terms"]
PRIVATE_DIRS = ["app", "info", "login", "ops", "p", "reset", "signup", "verify"]


def test_root_htaccess_keeps_no_cache_default():
    src = (COLLECTIONS / ".htaccess").read_text(encoding="utf-8")
    assert 'Header set Cache-Control "no-cache"' in src
    assert 'Header always set Referrer-Policy "no-referrer"' in src


def test_root_htaccess_public_cache_only_for_landing_page():
    src = (COLLECTIONS / ".htaccess").read_text(encoding="utf-8")
    assert '<If "%{REQUEST_URI} =~ m#^/collections/(index\\.html)?$#">' in src
    assert src.count(PUBLIC_CACHE) == 1


@pytest.mark.parametrize("folder", PUBLIC_DIRS)
def test_public_folders_have_short_cache(folder):
    path = COLLECTIONS / folder / ".htaccess"
    assert (COLLECTIONS / folder / "index.html").is_file()
    assert path.is_file()
    assert PUBLIC_CACHE in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("folder", PRIVATE_DIRS)
def test_private_folders_have_no_htaccess(folder):
    assert (COLLECTIONS / folder).is_dir()
    assert not list((COLLECTIONS / folder).rglob(".htaccess"))
