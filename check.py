import re
import requests
from concurrent.futures import ThreadPoolExecutor
from common import load_seen, save_seen, queue_alerts, flush_alerts, norm, to_epoch, is_recent_post, is_north_america

# Board names (the part of the careers URL after the platform's domain).
# The script tries Greenhouse, Lever, Ashby, then Rippling for each name and remembers the one that works.
# A name that works on none logs "no board found": fix its spelling by opening a real job link.
SLUGS = [
    # your list
    "figma", "doordashusa", "pinterest", "notion", "coinbase",
    # large tech and fintech
    "stripe", "airbnb", "anthropic", "openai", "databricks", "cloudflare", "datadog",
    "mongodb", "gitlab", "discord", "reddit", "lyft", "robinhood", "instacart",
    "twitch", "asana", "samsara", "gusto", "webflow", "hubspotjobs", "roblox",
    # Lever and Ashby-heavy startups
    "spotify", "palantir", "ramp", "plaid", "vercel", "linear", "supabase", "posthog",
    # Canadian offices
    "wealthsimple", "faire",
    # AI and deep tech
    # xAI's roles are posted on SpaceX's board, so "spacex" covers both.
    "cohere", "perplexity", "scaleai", "replit", "waymo", "spacex",
    "andurilindustries", "nuro", "aurora-operations-inc", "applied",
    # Productivity, fintech, and infrastructure
    "dropbox", "duolingo", "affirm", "block", "brex", "rippling", "chime", "sofi",
    "twilio", "okta", "purestorage", "elastic", "confluent",
    # Quant firms
    "drweng", "optiverus", "flowtraders", "akunacapitaloci", "jumptrading", "imc",
    "wehrtyou", "towerresearchcapital",
]
# Not listed: Cursor (Anysphere) has no public job board and no open roles right now.
# Citadel Securities, Two Sigma and D. E. Shaw use their own careers sites with no public
# job API; their roles still come through the Simplify feed when Simplify lists them.

# Optional nicer names for the Discord message. Anything missing falls back to slug.title().
DISPLAY = {
    "doordashusa": "DoorDash",
    "gitlab": "GitLab",
    "hubspotjobs": "HubSpot",
    "mongodb": "MongoDB",
    "openai": "OpenAI",
    "posthog": "PostHog",
    # AI and deep tech
    "cohere": "Cohere",
    "perplexity": "Perplexity AI",
    "scaleai": "Scale AI",
    "replit": "Replit",
    "waymo": "Waymo",
    "spacex": "SpaceX / xAI",
    "andurilindustries": "Anduril",
    "nuro": "Nuro",
    "aurora-operations-inc": "Aurora Innovation",
    "applied": "Applied Intuition",
    # Productivity, fintech, and infrastructure
    "dropbox": "Dropbox",
    "duolingo": "Duolingo",
    "affirm": "Affirm",
    "block": "Block",
    "brex": "Brex",
    "rippling": "Rippling",
    "chime": "Chime",
    "sofi": "SoFi",
    "twilio": "Twilio",
    "okta": "Okta",
    "purestorage": "Pure Storage",
    "elastic": "Elastic",
    "confluent": "Confluent",
    # Quant firms
    "drweng": "DRW",
    "optiverus": "Optiver",
    "flowtraders": "Flow Traders",
    "akunacapitaloci": "Akuna Capital",
    "jumptrading": "Jump Trading",
    "imc": "IMC Trading",
    "wehrtyou": "Hudson River Trading",
    "towerresearchcapital": "Tower Research",
}

INTERN = re.compile(r"\b(intern|internship|co-?op)\b", re.I)
SOFTWARE = re.compile(
    r"\b(software|swe|sde|developer|backend|back-end|frontend|front-end|full[- ]?stack|"
    r"platform|infrastructure|devops|sre|mobile|ios|android|machine learning|ml|"
    r"data engineer|security engineer|engineer)\b", re.I)
EXCLUDE = re.compile(
    r"\b(mechanical|electrical|civil|chemical|hardware|manufacturing|sales|"
    r"marketing|finance|legal|recruit|hr)\b", re.I)

ORDER = ["greenhouse", "lever", "ashby", "rippling"]


def wanted(title, location):
    if not (INTERN.search(title) and SOFTWARE.search(title)) or EXCLUDE.search(title):
        return False
    return is_north_america(location)


def fetch(ats, slug):
    """Returns a list of (title, url, location, posted_epoch)."""
    if ats == "greenhouse":
        r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", timeout=20)
        r.raise_for_status()
        return [(j["title"], j["absolute_url"], (j.get("location") or {}).get("name", ""),
                 to_epoch(j.get("first_published")))
                for j in r.json()["jobs"]]
    if ats == "lever":
        r = requests.get(f"https://api.lever.co/v0/postings/{slug}?mode=json", timeout=20)
        r.raise_for_status()
        # Lever's createdAt is when the job was created, often days before it went public,
        # so it's left out: a role new to us is treated as just posted ("just detected").
        return [(j["text"], j["hostedUrl"], (j.get("categories") or {}).get("location", ""), None)
                for j in r.json()]
    if ats == "ashby":
        r = requests.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", timeout=20)
        r.raise_for_status()
        return [(j["title"], j["jobUrl"], j.get("location", ""), to_epoch(j.get("publishedAt")))
                for j in r.json()["jobs"] if j.get("isListed", True)]
    if ats == "rippling":  # Rippling's job board API gives no posting date
        r = requests.get(f"https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs", timeout=20)
        r.raise_for_status()
        return [(j["name"], j["url"], (j.get("workLocation") or {}).get("label", ""), None)
                for j in r.json()]
    return []


_reported_missing = set()


def find_jobs(slug, ats_map):
    order = [ats_map[slug]] if slug in ats_map else ORDER
    for ats in order:
        try:
            jobs = fetch(ats, slug)
        except Exception:
            continue
        ats_map[slug] = ats
        return jobs
    if slug not in _reported_missing:  # log once per process, not every poll
        _reported_missing.add(slug)
        print(f"{slug}: no board found")
    return None


def run(state):
    """One pass over every board. Updates state in place; sends Discord alerts for new roles."""
    seen = set(state["urls"])
    known_boards = set(state["ats_map"])  # boards checked on an earlier pass
    new = []

    # Fetch all boards in parallel so a full pass takes seconds, not minutes.
    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(lambda s: (s, find_jobs(s, state["ats_map"])), SLUGS))

    for slug, jobs in results:
        if jobs is None:
            continue
        name = DISPLAY.get(slug, slug.title())
        for title, url, location, posted in jobs:
            key = norm(url)
            if key in seen or not wanted(title, location):
                continue
            seen.add(key)
            # A board's first pass only records its existing roles, so adding a company
            # doesn't flood Discord. Undated roles (Lever, Rippling) count as just posted.
            if slug in known_boards and (posted is None or is_recent_post(posted)):
                new.append((name, title, location, url, posted))

    queue_alerts(state, "direct", new, "Company boards")
    state["urls"] = list(seen)
    return len(new)


if __name__ == "__main__":
    state = load_seen()
    run(state)
    flush_alerts(state)
    save_seen(state)
