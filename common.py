import json, os, pathlib, re, time, requests
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

SEEN_FILE = pathlib.Path("seen.json")
# Two channels: direct company boards (fastest, worth a ping) and the slower Simplify feed.
# Without DISCORD_WEBHOOK_SIMPLIFY, both go to DISCORD_WEBHOOK.
WEBHOOKS = {
    "direct": os.environ["DISCORD_WEBHOOK"],
    "simplify": os.environ.get("DISCORD_WEBHOOK_SIMPLIFY") or os.environ["DISCORD_WEBHOOK"],
}
ROLES_PER_MESSAGE = 10        # Discord allows 10 embeds per message; extra roles wait for the next pass
FLOOD_LIMIT = 50              # more new roles than this in one pass means seen.json was probably lost
REPEAT_WINDOW = 24 * 60 * 60  # don't re-alert the same company + title (another city or source) for 24h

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
BARE_CODE = re.compile(r"^\s*(" + "|".join(STATE_CODES) + r")\s*$")  # location is just "NC"


def is_north_america(location_text):
    """True for US/Canada locations, and for jobs with no location listed."""
    if not location_text or not location_text.strip():
        return True
    return bool(NA_WORDS.search(location_text) or NA_CODES.search(location_text)
                or BARE_CODE.match(location_text))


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
    state.setdefault("pending", [])       # roles waiting to be sent to Discord
    state.setdefault("recent_roles", {})  # role key -> epoch it was last alerted
    return state


def save_seen(state):
    state["urls"] = sorted(set(state["urls"]))
    state["seeded"] = sorted(set(state["seeded"]))
    SEEN_FILE.write_text(json.dumps(state, indent=0))


def role_key(company, title):
    """Same company + same title = same role, whatever the city or source."""
    clean = lambda t: re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()
    return f"{clean(company)}|{clean(title)}"


def queue_alerts(state, channel, postings, source):
    """Queue new postings, given as (company, title, location, url, posted) tuples.

    If a single pass finds more than FLOOD_LIMIT, the saved history was most likely
    lost, so the roles stay recorded as seen and one warning is posted instead.
    """
    if len(postings) > FLOOD_LIMIT:
        post(channel, {"content": f"\u26a0\ufe0f {source}: {len(postings)} roles looked new at once, so "
                                  "they were recorded without alerts. This usually means seen.json "
                                  "was reset. No action needed unless it keeps happening."})
        return
    for company, title, location, url, posted in postings:
        state["pending"].append({"channel": channel, "company": company, "title": title,
                                 "location": location or "", "url": url, "posted": posted})


def flush_alerts(state):
    """Send queued roles: one alert per role, up to ROLES_PER_MESSAGE roles per message."""
    now = time.time()
    recent = {k: t for k, t in state["recent_roles"].items() if now - t < REPEAT_WINDOW}

    groups = {}  # role key -> queued postings for it (every city, every source)
    for item in state["pending"]:
        k = role_key(item["company"], item["title"])
        if k not in recent:  # already alerted recently: drop the duplicate
            groups.setdefault(k, []).append(item)

    leftover = []
    for channel in WEBHOOKS:
        # A role found by both sources goes to the direct channel.
        mine = [(k, g) for k, g in groups.items()
                if ("direct" if any(i["channel"] == "direct" for i in g) else "simplify") == channel]
        batch, rest = mine[:ROLES_PER_MESSAGE], mine[ROLES_PER_MESSAGE:]
        if batch:
            sent = post(channel, _message([g for _, g in batch]))
            print(f"{time.strftime('%H:%M:%S')} discord {channel}: {len(batch)} role(s) -> "
                  f"{ {True: 'sent', False: 'failed, will retry', None: 'rejected'}[sent] }")
            if sent is False:  # Discord unreachable or webhook broken: try again next pass
                rest = mine
            else:  # sent, or rejected as malformed (retrying wouldn't help)
                for k, _ in batch:
                    recent[k] = now
        for _, g in rest:
            leftover.extend(g)

    state["pending"] = leftover
    state["recent_roles"] = recent


def _message(groups):
    embeds = [_embed(g) for g in groups]
    names = ", ".join(dict.fromkeys(g[0]["company"] for g in groups))
    n = len(groups)
    return {"content": f"**{n} new role{'s' if n > 1 else ''}:** {names}"[:1900], "embeds": embeds}


def _embed(group):
    first = group[0]
    urls = list(dict.fromkeys(i["url"] for i in group))
    posted = min((i["posted"] for i in group if i["posted"]), default=None)
    when = f"<t:{posted}:R>" if posted else "just detected"
    if len(urls) == 1:
        desc = f"**City:** {first['location'] or 'Not listed'}\n**Posted:** {when}\n**Apply:** {urls[0]}"
    else:
        where = {i["url"]: i["location"] or "Apply" for i in group}
        desc = f"**Posted:** {when}\n**{len(urls)} listings:**"
        for idx, u in enumerate(urls):
            line = f"\n[{where[u].replace(']', ')')}]({u})"
            if len(desc) + len(line) > 500:  # keep the whole message under Discord's 6000-char limit
                desc += f"\n...and {len(urls) - idx} more"
                break
            desc += line
    return {"title": f"{first['company']} \u2014 {first['title']}"[:256], "url": first["url"],
            "description": desc}


def post(channel, payload):
    """True if Discord accepted it, None if Discord rejected it as invalid, False if unreachable."""
    for _ in range(3):
        try:
            r = requests.post(WEBHOOKS[channel], json=payload, timeout=10)
        except requests.RequestException:
            time.sleep(2)
            continue
        if r.ok:
            return True
        if r.status_code == 429:  # rate limited
            try:
                wait = float(r.json().get("retry_after", 2))
            except ValueError:
                wait = 2
            time.sleep(min(wait, 30))
            continue
        if r.status_code >= 500:
            time.sleep(2)
            continue
        if r.status_code in (401, 403, 404):  # the webhook URL itself is wrong or deleted
            if WEBHOOKS[channel] != WEBHOOKS["direct"]:
                print(f"discord {channel} webhook is invalid ({r.status_code}); "
                      "sending to the main channel instead. Check the DISCORD_WEBHOOK_SIMPLIFY secret.")
                return post("direct", payload)
            print(f"discord main webhook is invalid ({r.status_code}). Check the DISCORD_WEBHOOK secret.")
            return False  # keep the roles queued until the webhook is fixed
        print(f"discord rejected message ({r.status_code}): {r.text[:200]}")
        return None
    return False
