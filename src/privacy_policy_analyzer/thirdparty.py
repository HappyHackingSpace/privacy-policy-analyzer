"""Compare the third parties a site's homepage loads with the ones its privacy policy names.

Only the static HTML is read (tags and inline scripts), so services injected later by a
tag manager are missed: a clean result means "nothing undisclosed was seen", not "none".
"""

import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from privacy_policy_analyzer.fetching import _http_get

__all__ = [
    "KNOWN_SERVICES",
    "SECOND_LEVEL_LABELS",
    "check_third_parties",
    "registrable_domain",
    "third_party_hosts",
]

# Company -> (names a policy would use, host suffixes). Kept to common trackers,
# analytics, ads, session replay, and support widgets: the services a policy must name.
KNOWN_SERVICES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "Google": (
        ("google",),
        (
            "google-analytics.com",
            "googletagmanager.com",
            "doubleclick.net",
            "googlesyndication.com",
            "googleadservices.com",
            "google.com",
            "youtube.com",
        ),
    ),
    "Meta": (
        ("facebook", "meta platforms", "meta pixel", "instagram"),
        ("facebook.net", "facebook.com", "instagram.com"),
    ),
    "Microsoft": (("microsoft", "bing"), ("clarity.ms", "bing.com")),
    "LinkedIn": (("linkedin",), ("licdn.com", "linkedin.com")),
    "X (Twitter)": (
        ("twitter", "x corp"),
        ("twitter.com", "twimg.com", "ads-twitter.com"),
    ),
    "TikTok": (("tiktok", "bytedance"), ("tiktok.com", "tiktokcdn.com")),
    "Pinterest": (("pinterest",), ("pinterest.com", "pinimg.com")),
    "Snap": (("snapchat", "snap inc"), ("snapchat.com", "sc-static.net")),
    "Reddit": (("reddit",), ("redditstatic.com", "reddit.com")),
    "Amazon Ads": (("amazon",), ("amazon-adsystem.com",)),
    "Adobe": (("adobe",), ("omtrdc.net", "demdex.net", "adobedtm.com", "2o7.net")),
    "Criteo": (("criteo",), ("criteo.com", "criteo.net")),
    "Taboola": (("taboola",), ("taboola.com",)),
    "Outbrain": (("outbrain",), ("outbrain.com",)),
    "Quantcast": (("quantcast",), ("quantserve.com", "quantcount.com")),
    "Yandex": (("yandex",), ("yandex.ru", "yandex.com")),
    "Hotjar": (("hotjar",), ("hotjar.com", "hotjar.io")),
    "FullStory": (("fullstory",), ("fullstory.com",)),
    "Mixpanel": (("mixpanel",), ("mixpanel.com", "mxpnl.com")),
    "Amplitude": (
        ("amplitude inc", "amplitude analytics", "amplitude.com"),
        ("amplitude.com",),
    ),
    "Heap": (
        ("heap analytics", "heap inc", "heapanalytics"),
        ("heapanalytics.com", "heap-api.com"),
    ),
    "Segment": (
        ("twilio segment", "segment.com", "segment.io", "segment inc"),
        ("segment.com", "segment.io"),
    ),
    "HubSpot": (
        ("hubspot",),
        ("hubspot.com", "hs-scripts.com", "hs-analytics.net", "hsforms.net"),
    ),
    "Intercom": (("intercom",), ("intercom.io", "intercomcdn.com")),
    "Zendesk": (("zendesk",), ("zendesk.com", "zdassets.com")),
    "Optimizely": (("optimizely",), ("optimizely.com",)),
    "Sentry": (("sentry",), ("sentry.io", "sentry-cdn.com")),
    "New Relic": (("new relic", "newrelic"), ("nr-data.net", "newrelic.com")),
    "Cloudflare": (("cloudflare",), ("cloudflareinsights.com",)),
    "Stripe": (("stripe",), ("stripe.com", "stripe.network")),
    "OneTrust": (("onetrust",), ("cookielaw.org", "onetrust.com")),
    "Cookiebot": (("cookiebot", "usercentrics"), ("cookiebot.com",)),
}

_URL_IN_SCRIPT = re.compile(
    r"(?:https?:)?//([a-z0-9-]+(?:\.[a-z0-9-]+)+)", re.IGNORECASE
)
_RESOURCE_ATTRS = (
    ("script", "src"),
    ("img", "src"),
    ("iframe", "src"),
    ("link", "href"),
    ("source", "src"),
)


# Second-level labels that country TLDs use as public suffixes (example.co.uk, example.com.br).
# A short list instead of the public suffix list: the browser extension needs the same rule.
SECOND_LEVEL_LABELS = frozenset(
    {
        "ac",
        "co",
        "com",
        "edu",
        "gob",
        "go",
        "gov",
        "gouv",
        "ltd",
        "mil",
        "ne",
        "net",
        "nic",
        "or",
        "org",
        "plc",
        "sch",
    }
)


def registrable_domain(host: str) -> str:
    """Approximate registrable domain: the last two labels, or three when the second-to-last
    is a known country second level (example.co.uk). Avoids a public-suffix dependency."""
    labels = host.lower().rstrip(".").split(".")
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in SECOND_LEVEL_LABELS:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def _host(url: str) -> str | None:
    try:
        return urlsplit(url.strip()).hostname
    except ValueError:  # malformed, e.g. an unclosed IPv6 bracket in a page's markup
        return None


def third_party_hosts(html: str, site_url: str) -> set[str]:
    """Hosts referenced by the page's resources and inline scripts, minus the site's own."""
    own = registrable_domain(urlsplit(site_url).hostname or "")
    soup = BeautifulSoup(html, "html.parser")
    hosts: set[str] = set()
    for tag, attr in _RESOURCE_ATTRS:
        for node in soup.find_all(tag):
            value = node.get(attr)
            if isinstance(value, str) and (host := _host(value)):
                hosts.add(host.lower())
    for script in soup.find_all("script", src=False):
        hosts.update(m.lower() for m in _URL_IN_SCRIPT.findall(script.get_text()))
    return {h for h in hosts if "." in h and registrable_domain(h) != own}


def _service_for(host: str) -> str | None:
    for name, (_, suffixes) in KNOWN_SERVICES.items():
        if any(host == s or host.endswith("." + s) for s in suffixes):
            return name
    return None


def _named(policy_text: str, aliases: tuple[str, ...]) -> bool:
    return any(
        re.search(rf"\b{re.escape(a)}\b", policy_text, re.IGNORECASE) for a in aliases
    )


def check_third_parties(site_url: str, policy_text: str) -> dict | None:
    """Report known third-party services on the site's homepage and whether the policy names them.

    Returns None when the homepage cannot be fetched.
    """
    parts = urlsplit(site_url)
    homepage = f"{parts.scheme}://{parts.netloc}/"
    resp = _http_get(homepage)
    if resp is None:
        return None
    # The homepage may redirect to the site's real domain (twitter.com to x.com).
    homepage = resp.url or homepage
    hosts = third_party_hosts(resp.text, homepage)
    services: dict[str, list[str]] = {}
    unrecognized: list[str] = []
    for host in sorted(hosts):
        if name := _service_for(host):
            services.setdefault(name, []).append(host)
        else:
            unrecognized.append(host)
    found = [
        {
            "name": name,
            "hosts": found_hosts,
            "named_in_policy": _named(policy_text, KNOWN_SERVICES[name][0]),
        }
        for name, found_hosts in sorted(services.items())
    ]
    return {
        "checked_url": homepage,
        "services": found,
        "not_named": [s["name"] for s in found if not s["named_in_policy"]],
        "unrecognized_hosts": unrecognized,
        "note": "Static HTML only; services loaded later by scripts are not seen.",
    }
