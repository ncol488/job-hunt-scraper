# SWE Internship & Co-op Job Scraper

An automated GitHub Actions scraper that monitors **Greenhouse**, **Lever**, **Ashby**, **Rippling**, and the **SimplifyJobs Summer 2027** repository every 60 seconds for new North American Software Engineering internships and co-op roles, sending real-time alerts to Discord.

---

## Features

- **Multi-ATS Auto-Discovery (`check.py`):** Automatically probes Greenhouse, Lever, Ashby, and Rippling public APIs for each configured company slug and caches which platform works in `seen.json`.
- **SimplifyJobs Feed Integration (`check_simplify.py`):** Monitors the `SimplifyJobs/Summer2027-Internships` JSON feed to catch roles at companies using Workday or custom portals (e.g., FAANG, Nvidia, Adobe).
- **Smart Filtering:**
  - **Roles:** Matches software engineering, backend, frontend, full-stack, mobile, ML, data, security, infrastructure, and devops internships/co-ops while filtering out non-software roles (mechanical, electrical, hardware, sales, marketing, etc.).
  - **Locations:** Filters for US states, Canadian provinces, major North American tech hubs, and remote roles.
- **Freshness:** Company-board roles alert only if posted within the last 6 hours; Simplify roles within the last 7 days, since Simplify lists roles late (`MAX_AGE_HOURS` in `common.py`). Older ones are recorded silently. Lever and Rippling roles, whose boards give no reliable publish time, alert when first detected.
- **Flood Protection:**
  - **One alert per role, never in both channels:** the same job (matched by its job ID, or by company + title with names like "IMC Trading"/"IMC" treated as the same) becomes one alert listing every city. Once alerted in either channel, it isn't posted again for 10 days, so a role already in the main channel never shows up later in the Simplify channel.
  - **Silent seeding per board:** a newly added company's existing roles are recorded without alerts; only roles posted after that are sent.
  - **Batched messages:** each pass sends at most one Discord message per channel, holding up to 10 roles. Extra roles wait for the next pass instead of being dropped.
  - **Lost-history guard:** if one pass finds more than 50 new roles (usually a reset `seen.json`), they're recorded silently and a single warning is posted.
  - **Two channels (optional):** set a `DISCORD_WEBHOOK_SIMPLIFY` secret to send the slower Simplify feed to a separate channel. Without it, everything goes to `DISCORD_WEBHOOK`.
- **URL Deduplication:** Strips tracking parameters (`utm_*`, `ref`, `gh_src`) so the same job isn't alerted twice across platforms.
- **Dynamic Discord Timestamps:** Uses native Discord relative timestamps (`<t:epoch:R>`) so posting ages stay accurate after delivery.

---

## Repository Structure

```text
├── .github/
│   └── workflows/
│       └── check.yml       # Long-running job: polls every 60s for ~6h, then the next queued run takes over
├── common.py               # Shared filtering, URL normalization, state management, and Discord webhook logic
├── check.py                # Scrapes Greenhouse, Lever, Ashby, and Rippling job boards
├── check_simplify.py       # Scrapes the SimplifyJobs Summer 2027 listings JSON
├── poll.py                 # Runs both scrapers in a 60-second loop and pushes seen.json periodically
└── seen.json               # Auto-generated state file tracking seen URLs and cached ATS platforms
```
