import re
import requests
from common import load_seen, save_seen, queue_alerts, flush_alerts, norm, to_epoch, is_recent_post, is_north_america

URL = ("https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/"
       "dev/.github/scripts/listings.json")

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


def run(state):
    """One pass over the Simplify feed. Updates state in place; sends Discord alerts."""
    listings = requests.get(URL, timeout=30).json()
    current = [l for l in listings if l.get("url") and wanted(l)]

    first_run = "simplify" not in state["seeded"]
    seen = set(state["urls"])

    recent = []
    for listing in current:
        key = norm(listing["url"])
        if key in seen:
            continue
        seen.add(key)
        posted = to_epoch(listing.get("date_posted"))
        if is_recent_post(posted, "simplify"):
            recent.append((listing, posted))

    if not first_run:  # the first run only records what already exists
        queue_alerts(state, "simplify", [
            (l["company_name"], l["title"], ", ".join((l.get("locations") or [])[:3]), l["url"], posted)
            for l, posted in recent], "Simplify feed")

    state["urls"] = list(seen | {norm(l["url"]) for l in current})
    if "simplify" not in state["seeded"]:
        state["seeded"].append("simplify")
    return len(recent)


if __name__ == "__main__":
    state = load_seen()
    run(state)
    flush_alerts(state)
    save_seen(state)
