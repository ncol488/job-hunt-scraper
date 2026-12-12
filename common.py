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
# Once a role is alerted, the same role (another city, or the other source) isn't alerted again
# for 10 days. Simplify often lists a role days after the company posts it.
REPEAT_WINDOW = 10 * 24 * 60 * 60
# Only alert roles posted within this many hours; older ones are recorded silently.
# Company boards: by 6h you're no longer early, and old roles would bury fresh ones.
# Simplify: it lists roles hours or days after they're posted, so it gets a wider window.
MAX_AGE_HOURS = {"direct": 6, "simplify": 7 * 24}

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


def is_recent_post(value, channel="direct"):
    posted = to_epoch(value)
    if posted is None:
        return False
    age = time.time() - posted
    return -300 <= age <= MAX_AGE_HOURS[channel] * 60 * 60  # small allowance for clock skew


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


_COMPANY_FILLER = re.compile(
    r"\b(the|inc|llc|ltd|corp|corporation|company|co|technologies|technology|trading|securities|"
    r"capital|group|holdings|labs)\b")
_TITLE_FILLER = re.compile(r"\b(summer|fall|autumn|winter|spring|20\d\d)\b")


def _clean(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def company_keys(name):
    """Every name a company might go by: "SpaceX / xAI" -> {spacex, xai}, "IMC Trading" -> {imc}."""
    keys = set()
    for part in re.split(r"[/|()]", name or ""):
        cleaned = _clean(part)
        key = _COMPANY_FILLER.sub(" ", cleaned).replace(" ", "") or cleaned.replace(" ", "")
        if key:
            keys.add(key)
    return keys


def title_key(title):
    """"Software Engineer Internship - Summer 2027" and "Software Engineer Intern" match."""
    t = re.sub(r"\binternship\b", "intern", _clean(title))
    return re.sub(r"\s+", " ", _TITLE_FILLER.sub(" ", t)).strip()


def job_id(url):
    """The job's ID on its hiring system, so the same job matches even under a different URL."""
    for pattern in (r"gh_jid=(\d+)", r"greenhouse\.io/[^/]+/jobs/(\d+)",
                    r"greenhouse\.io/embed/job_app\?(?:.*&)?token=(\d+)",
                    r"(?:lever\.co|ashbyhq\.com|ats\.rippling\.com)/[^?#]*?([0-9a-f]{8}-[0-9a-f-]{27})"):
        m = re.search(pattern, url or "", re.I)
        if m:
            return m.group(1).lower()
    return None


def role_keys(item):
    """Keys that identify a queued role: company + title (per company alias), plus its job ID."""
    keys = {f"{c}|{title_key(item['title'])}" for c in company_keys(item["company"])}
    jid = job_id(item["url"])
    if jid:
        keys.add(f"id:{jid}")
    return keys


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
    """Send queued roles: one alert per role, up to ROLES_PER_MESSAGE roles per message.

    A role already alerted in the last REPEAT_WINDOW, in either channel, is dropped.
    """
    now = time.time()
    recent = {k: t for k, t in state["recent_roles"].items() if now - t < REPEAT_WINDOW}

    groups = []  # [keys, postings]: the same role's postings (every city, every source)
    for item in state["pending"]:
        if item["posted"] and not is_recent_post(item["posted"], item["channel"]):
            continue  # waited in the queue (cap or Discord outage) until it got too old
        keys = role_keys(item)
        if keys & recent.keys():
            continue  # already alerted: don't post it again in either channel
        for group in groups:
            if group[0] & keys:
                group[0] |= keys
                group[1].append(item)
                break
        else:
            groups.append([keys, [item]])

    leftover = []
    for channel in WEBHOOKS:
        # A role found by both sources goes to the direct (main) channel.
        mine = [(keys, g) for keys, g in groups
                if ("direct" if any(i["channel"] == "direct" for i in g) else "simplify") == channel]
        batch, rest = mine[:ROLES_PER_MESSAGE], mine[ROLES_PER_MESSAGE:]
        if batch:
            # Company-board postings first, so the card shows their name, title and link.
            sent = post(channel, _message([sorted(g, key=lambda i: i["channel"] != "direct")
                                           for _, g in batch]))
            print(f"{time.strftime('%H:%M:%S')} discord {channel}: {len(batch)} role(s) -> "
                  f"{ {True: 'sent', False: 'failed, will retry', None: 'rejected'}[sent] }")
            if sent is False:  # Discord unreachable or webhook broken: try again next pass
                rest = mine
            else:  # sent, or rejected as malformed (retrying wouldn't help)
                for keys, _ in batch:
                    recent.update(dict.fromkeys(keys, now))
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
