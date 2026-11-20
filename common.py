import json, os, pathlib, re, time, requests
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

SEEN_FILE = pathlib.Path("seen.json")
WEBHOOK = os.environ["DISCORD_WEBHOOK"]

STATE_CODES = (
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ "
    "NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC "
    "AB BC MB NB NL NS NT NU ON PE QC SK YT"
).split()
NA_WORDS = re.compile(
    r"\b(canada|united states|usa|u\.s\.|remote|new york|san francisco|seattle|austin|boston|"
    r"toronto|vancouver|montreal|ottawa|waterloo|los angeles|chicago|denver|atlanta|"
    r"mountain view|palo alto|menlo park|sunnyvale|redmond|bellevue|san jose)\b", re.I)
NA_CODES = re.compile(r",\s*(" + "|".join(STATE_CODES) + r")\b")  # case-sensitive on purpose


def is_north_america(location_text):
    """True for US/Canada locations, and for jobs with no location listed."""
    if not location_text or not location_text.strip():
        return True
    return bool(NA_WORDS.search(location_text) or NA_CODES.search(location_text))


def to_epoch(value):
    """Accepts an ISO string, seconds, or milliseconds. Returns epoch seconds or None."""
    if value is None or value == "":
        return None
    try:
        if isinstance(value, (int, float)):
            v = float(value)
            return int(v / 1000) if v > 1e12 else int(v)
        return int(datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp())
    except Exception:
        return None


def is_recent_post(value):
    posted = to_epoch(value)
    if posted is None:
        return False
    age = time.time() - posted
    return 0 <= age <= 7 * 24 * 60 * 60


def norm(url):
    """Strip tracking params and trailing slashes so the same job matches across sources."""
    p = urlsplit(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query)
         if not (k.lower().startswith("utm_") or k.lower() in {"ref", "source", "src", "gh_src"})]
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), urlencode(q), ""))


def load_seen():
    state = json.loads(SEEN_FILE.read_text()) if SEEN_FILE.exists() else {}
    state.setdefault("seeded", [])
    state.setdefault("urls", [])
    state.setdefault("ats_map", {})
    return state


def save_seen(state):
    state["urls"] = sorted(set(state["urls"]))
    state["seeded"] = sorted(set(state["seeded"]))
    SEEN_FILE.write_text(json.dumps(state, indent=0))


def notify(company, role, location, url, posted=None):
    when = f"<t:{posted}:R>" if posted else "time unknown (just detected)"
    msg = (f"**{company}**\n"
           f"**Role:** {role}\n"
           f"**City:** {location or 'Not listed'}\n"
           f"**Posted:** {when}\n"
           f"**Apply:** {url}")[:1900]
    r = requests.post(WEBHOOK, json={"content": msg}, timeout=10)
    if r.status_code == 429:  # rate limited: wait and retry once
        time.sleep(float(r.json().get("retry_after", 2)))
        requests.post(WEBHOOK, json={"content": msg}, timeout=10)
    time.sleep(1)