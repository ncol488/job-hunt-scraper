import re
import requests
from common import load_seen, save_seen, notify, norm, is_north_america

URL = ("https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/"
       "dev/.github/scripts/listings.json")
MAX_ALERTS = 25  # safety cap per run

SOFTWARE = re.compile(
    r"\b(software|swe|sde|developer|backend|back-end|frontend|front-end|full[- ]?stack|"
    r"platform|infrastructure|devops|sre|mobile|ios|android|machine learning|ml|"
    r"data engineer|security engineer|engineer)\b", re.I)
EXCLUDE = re.compile(r"\b(mechanical|electrical|civil|chemical|hardware|manufacturing)\b", re.I)


def wanted(l):
    if not (l.get("active") and l.get("is_visible", True)):
        return False
    title = l.get("title", "")
    if not SOFTWARE.search(title) or EXCLUDE.search(title):
        return False
    return is_north_america(" | ".join(l.get("locations") or []))


listings = requests.get(URL, timeout=30).json()
current = [l for l in listings if l.get("url") and wanted(l)]

state = load_seen()
first_run = "simplify" not in state["seeded"]
seen = set(state["urls"])

new = [l for l in current if norm(l["url"]) not in seen]

if not first_run:
    for l in new[:MAX_ALERTS]:
        locs = ", ".join((l.get("locations") or [])[:3]) or "Not listed"
        notify(l["company_name"], l["title"], locs, l["url"], l.get("date_posted"))
    if len(new) > MAX_ALERTS:
        notify("Simplify list", f"{len(new) - MAX_ALERTS} more new roles not shown.", "", URL)

state["urls"] = list(seen | {norm(l["url"]) for l in current})
state["seeded"].append("simplify")
save_seen(state)