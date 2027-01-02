"""Whether the investment hub is publicly released, as deployed.

The release switch lives in deploy/site-release.json. At deploy,
`scripts/site_release.py --backend-state backend/hub_release.json` copies its
non-secret `hub_release` flag into this file beside the app (git-ignored), so
the API follows the deployed site with no server or database step.

When released, the public tracker API and the missing-offer form are open to
everyone: no preview password. Without the file the hub is not released.
Admin is never affected by this: it always needs the admin API credentials.
"""

import json
from pathlib import Path

RELEASE_FILE = Path(__file__).resolve().parents[2] / "hub_release.json"


def released() -> bool:
    try:
        data = json.loads(RELEASE_FILE.read_text())
    except (FileNotFoundError, ValueError, OSError):
        return False
    return isinstance(data, dict) and data.get("hub_release") is True
