import re
import requests
from common import load_seen, save_seen, notify, norm, to_epoch, is_recent_post, is_north_america

# Board names (the part of the careers URL after the platform's domain).
# The script tries Greenhouse, Lever, then Ashby for each name and remembers the one that works.
# A name that works on none logs "no board found": fix its spelling by opening a real job link.
SLUGS = [
    # your list
    "figma", "doordashusa", "pinterest", "notion", "coinbase",
    # large tech and fintech
    "stripe", "airbnb", "anthropic", "openai", "databricks", "cloudflare", "datadog",
    "mongodb", "gitlab", "discord", "reddit", "lyft", "robinhood", "instacart",
    "twitch", "asana", "samsara", "gusto", "webflow", "hubspot", "roblox",
    # Lever and Ashby-heavy startups
    "spotify", "palantir", "ramp", "plaid", "vercel", "linear", "supabase", "posthog",
    # Canadian offices
    "wealthsimple", "faire", "ada",
    # AI and deep tech
    "cohere", "perplexity", "scaleai", "anysphere", "replit", "xai", "waymo", "spacex",
    "andurilindustries", "nuro", "aurora", "appliedintuition",
    # Productivity, fintech, and infrastructure
    "dropbox", "duolingo", "affirm", "block", "brex", "rippling", "chime", "sofi",
    "twilio", "okta", "purestorage", "elastic", "confluent",
    # Quant firms
    "drweng", "optiverus", "flowtraders", "akunacapitaloci", "jumptrading", "imc",
    "citadelsecurities", "hudsonrivertrading", "twosigma", "towerresearch", "deshaw",
]

# Optional nicer names for the Discord message. Anything missing falls back to slug.title().
DISPLAY = {
    "doordashusa": "DoorDash",
    "gitlab": "GitLab",
    "hubspot": "HubSpot",
    "mongodb": "MongoDB",
    "openai": "OpenAI",
    "posthog": "PostHog",
    # AI and deep tech
    "cohere": "Cohere",
    "perplexity": "Perplexity AI",
    "scaleai": "Scale AI",
    "anysphere": "Cursor (Anysphere)",
    "replit": "Replit",
    "xai": "xAI",
    "waymo": "Waymo",
    "spacex": "SpaceX",
    "andurilindustries": "Anduril",
    "nuro": "Nuro",
    "aurora": "Aurora Innovation",
    "appliedintuition": "Applied Intuition",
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
    "citadelsecurities": "Citadel Securities",
    "hudsonrivertrading": "Hudson River Trading",
    "twosigma": "Two Sigma",
    "towerresearch": "Tower Research",
    "deshaw": "D. E. Shaw",
}

INTERN = re.compile(r"\b(intern|internship|co-?op)\b", re.I)
SOFTWARE = re.compile(
    r"\b(software|swe|sde|developer|backend|back-end|frontend|front-end|full[- ]?stack|"
    r"platform|infrastructure|devops|sre|mobile|ios|android|machine learning|ml|"
    r"data engineer|security engineer|engineer)\b", re.I)
EXCLUDE = re.compile(
    r"\b(mechanical|electrical|civil|chemical|hardware|manufacturing|sales|"
    r"marketing|finance|legal|recruit|hr)\b", re.I)

MAX_ALERTS = 25  # safety cap per run
ORDER = ["greenhouse", "lever", "ashby"]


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
        return [(j["text"], j["hostedUrl"], (j.get("categories") or {}).get("location", ""),
                 to_epoch(j.get("createdAt")))
                for j in r.json()]
    if ats == "ashby":
        r = requests.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", timeout=20)
        r.raise_for_status()
        return [(j["title"], j["jobUrl"], j.get("location", ""), to_epoch(j.get("publishedAt")))
                for j in r.json()["jobs"] if j.get("isListed", True)]
    return []


def find_jobs(slug, ats_map):
    order = [ats_map[slug]] if slug in ats_map else ORDER
    for ats in order:
        try:
            jobs = fetch(ats, slug)
        except Exception:
            continue
        ats_map[slug] = ats
        return jobs
    print(f"{slug}: no board found")
    return None


state = load_seen()
first_run = "ats" not in state["seeded"]
seen = set(state["urls"])
new = []

for slug in SLUGS:
    jobs = find_jobs(slug, state["ats_map"])
    if jobs is None:
        continue
    name = DISPLAY.get(slug, slug.title())
    for title, url, location, posted in jobs:
        key = norm(url)
        if key in seen or not wanted(title, location):
            continue
        seen.add(key)
        if is_recent_post(posted):
            new.append((name, title, location, url, posted))

if not first_run:  # the first run only records what already exists
    for name, title, location, url, posted in new[:MAX_ALERTS]:
        notify(name, title, location, url, posted)
    if len(new) > MAX_ALERTS:
        notify("More postings", f"{len(new) - MAX_ALERTS} more new roles not shown.", "", None)

state["urls"] = list(seen)
state["seeded"].append("ats")
save_seen(state)