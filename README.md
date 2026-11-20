# SWE Internship & Co-op Job Scraper

An automated GitHub Actions scraper that monitors **Greenhouse**, **Lever**, **Ashby**, and the **SimplifyJobs Summer 2027** repository every 5 minutes for new North American Software Engineering internships and co-op roles, sending real-time alerts to Discord.

---

## Features

- **Multi-ATS Auto-Discovery (`check.py`):** Automatically probes Greenhouse, Lever, and Ashby public APIs for each configured company slug and caches which platform works in `seen.json`.
- **SimplifyJobs Feed Integration (`check_simplify.py`):** Monitors the `SimplifyJobs/Summer2027-Internships` JSON feed to catch roles at companies using Workday or custom portals (e.g., FAANG, Nvidia, Adobe).
- **Smart Filtering:**
  - **Roles:** Matches software engineering, backend, frontend, full-stack, mobile, ML, data, security, infrastructure, and devops internships/co-ops while filtering out non-software roles (mechanical, electrical, hardware, sales, marketing, etc.).
  - **Locations:** Filters for US states, Canadian provinces, major North American tech hubs, and remote roles.
- **Freshness:** Alerts only for postings dated within the past seven days; older or undated matching URLs are recorded without sending alerts.
- **Deduplication & Silent Seeding:** Strips tracking parameters (`utm_*`, `ref`, `gh_src`) to avoid duplicate alerts across platforms and silently records existing listings on the initial run so you aren't spammed on setup.
- **Dynamic Discord Timestamps:** Uses native Discord relative timestamps (`<t:epoch:R>`) so posting ages stay accurate after delivery.

---

## Repository Structure

```text
├── .github/
│   └── workflows/
│       └── check.yml       # Runs both scrapers every 5 minutes and commits seen.json
├── common.py               # Shared filtering, URL normalization, state management, and Discord webhook logic
├── check.py                # Scrapes Greenhouse, Lever, and Ashby job boards
├── check_simplify.py       # Scrapes the SimplifyJobs Summer 2027 listings JSON
└── seen.json               # Auto-generated state file tracking seen URLs and cached ATS platforms
```
