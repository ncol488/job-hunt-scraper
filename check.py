import json, os, re, time, pathlib, requests

SEEN_FILE = pathlib.Path("seen.json")
WEBHOOK = os.environ["DISCORD_WEBHOOK"]

# Verify each slug by opening the company's careers page and looking at the URL
# (boards.greenhouse.io/<slug>, jobs.lever.co/<slug>, jobs.ashbyhq.com/<slug>).
COMPANIES = {
    "greenhouse": ["examplecompany1"],
    "lever": ["examplecompany2"],
    "ashby": ["examplecompany3"],
}

INTERN = re.compile(r"\b(intern|internship|co-?op)\b", re.I)
SOFTWARE = re.compile(
    r"\b(software|swe|sde|developer|backend|back-end|frontend|front-end|full[- ]?stack|"
    r"platform|infrastructure|devops|sre|mobile|ios|android|machine learning|ml|"
    r"data engineer|security engineer|engineer)\b", re.I)
EXCLUDE = re.compile(
    r"\b(mechanical|electrical|civil|chemical|hardware|manufacturing|sales|"
    r"marketing|finance|legal|recruit|hr)\b", re.I)

# Leave empty to get every location.
LOCATIONS = ["canada", "ontario", "ottawa", "toronto", "remote"]

def wanted(title, location):
    if not (INTERN.search(title) and SOFTWARE.search(title)) or EXCLUDE.search(title):
        return False
    return not LOCATIONS or any(l in (location or "").lower() for l in LOCATIONS)

def fetch(ats, slug):
    if ats == "greenhouse":
        r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", timeout=20)
        r.raise_for_status()
        return [(j["id"], j["title"], j["absolute_url"], (j.get("location") or {}).get("name", ""))
                for j in r.json()["jobs"]]
    if ats == "lever":
        r = requests.get(f"https://api.lever.co/v0/postings/{slug}?mode=json", timeout=20)
        r.raise_for_status()
        return [(j["id"], j["text"], j["hostedUrl"], (j.get("categories") or {}).get("location", ""))
                for j in r.json()]
    if ats == "ashby":
        r = requests.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", timeout=20)
        r.raise_for_status()
        return [(j["id"], j["title"], j["jobUrl"], j.get("location", ""))
                for j in r.json()["jobs"]]
    return []

def notify(company, title, location, url):
    msg = f"**{company}**: {title}\n{location or 'Location not listed'}\n{url}"
    r = requests.post(WEBHOOK, json={"content": msg[:1900]}, timeout=10)
    if r.status_code == 429:  # rate limited, wait and retry once
        time.sleep(float(r.json().get("retry_after", 2)))
        requests.post(WEBHOOK, json={"content": msg[:1900]}, timeout=10)
    time.sleep(1)

first_run = not SEEN_FILE.exists()
seen = set(json.loads(SEEN_FILE.read_text())) if not first_run else set()

for ats, slugs in COMPANIES.items():
    for slug in slugs:
        try:
            jobs = fetch(ats, slug)
        except Exception as e:
            print(f"{ats}/{slug} failed: {e}")
            continue
        for job_id, title, url, location in jobs:
            key = f"{ats}:{slug}:{job_id}"
            if key in seen or not wanted(title, location):
                continue
            seen.add(key)
            if not first_run:  # first run only records what already exists
                notify(slug, title, location, url)

SEEN_FILE.write_text(json.dumps(sorted(seen)))