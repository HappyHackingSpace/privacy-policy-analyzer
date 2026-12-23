"""Global Privacy Control: does the site declare that it honors the browser's opt-out signal?

GPC (https://globalprivacycontrol.org) is a browser signal meaning "do not sell or share my
data"; California and several other US states require businesses to treat it as an opt-out.
A site may declare support in /.well-known/gpc.json. The file is optional, so its absence
does not prove the site ignores the signal; the policy text is checked for a mention too.
"""

import re
from typing import Any
from urllib.parse import urlsplit

from privacy_policy_analyzer.fetching import _http_get

__all__ = ["check_gpc"]

_MENTION = re.compile(r"global privacy control|\bGPC\b|opt-out preference signal", re.IGNORECASE)


def check_gpc(site_url: str, policy_text: str) -> dict[str, Any]:
    """``{"declared", "checked_url", "mentioned_in_policy"}``; declared is True only for ``{"gpc": true}``."""
    parts = urlsplit(site_url)
    url = f"{parts.scheme}://{parts.netloc}/.well-known/gpc.json"
    resp = _http_get(url)
    declared = False
    if resp is not None:
        try:
            body = resp.json()
        except ValueError:
            body = None
        declared = isinstance(body, dict) and body.get("gpc") is True
    return {"declared": declared, "checked_url": url, "mentioned_in_policy": bool(_MENTION.search(policy_text or ""))}
