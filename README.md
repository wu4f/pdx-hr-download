# PDX HR Download

Scripts for downloading applicant data from Portland State University's PeopleAdmin ATS at `jobs.hrc.pdx.edu`.

## Prerequisites

- Python 3.10+
- [Playwright](https://playwright.dev/python/) for browser automation:
  ```bash
  pip install playwright
  python3 -m playwright install chromium
  ```
- An X display (`DISPLAY` env var set) — the Chromium window must be visible for SSO login
- PSU HR admin credentials (separate from the public applicant-facing site)

## Authentication

The site has two separate login interfaces:

| Interface | URL | Used for |
|-----------|-----|----------|
| Public (applicant-facing) | `jobs.hrc.pdx.edu/postings/` | Job seekers — not used here |
| HR admin | `jobs.hrc.pdx.edu/hr/` | Managing postings and applicants |

Both use PSU Shibboleth SSO + Duo 2FA. On first run, a Chromium window opens automatically — complete the login there and the script continues. The session is saved to `auth.json` and reused on future runs until it expires.

> **Note:** `auth.json` contains your session credentials. Do not commit it to version control.

## ID mapping

PeopleAdmin uses two ID systems:

- **Position number** — the human-readable number shown in the HR admin UI, e.g. `D91822`
- **PA internal ID** — the numeric ID in the URL, e.g. `50363` in `/hr/postings/50363`

`download_applicants.py` can look up the PA ID from a position number automatically, or you can supply both to skip the lookup.

## Scripts

### `download_applicants.py` — spreadsheet exports

Downloads up to three XLS files summarising all applicants for a posting:

1. `applicants.xls` — full applicant list (name, status, submitted date, etc.)
2. `Supplemental Answers for <title>.xls` — screening/supplemental question answers
3. `evaluations.*` — evaluator/ranking scores (only present if scoring has begun)

```bash
# Look up PA ID automatically, then download
DISPLAY=:10.0 python3 download_applicants.py 91822

# Supply the PA ID directly to skip the lookup
DISPLAY=:10.0 python3 download_applicants.py 91822 50363

# List all Admin-type postings visible to this account
DISPLAY=:10.0 python3 download_applicants.py --list
```

Output lands in `applicants/D<position_number>/`.

### `download_applications.py` — individual documents

For each applicant, visits their application page and downloads every uploaded document (Resume, Cover Letter, Professional References, etc.).

```bash
# Pass the PeopleAdmin internal ID and a label for the output folder
DISPLAY=:10.0 python3 download_applications.py 50363 D91822
```

Output structure:

```
applicants/D91822/
├── Ron_Foo/
│   ├── 01_Resume_....pdf
│   ├── 02_Cover_Letter_....pdf
│   └── 03_Professional_References_....pdf
├── Janet_Bar/
│   └── ...
└── ...
```

## Typical workflow

Run both scripts for the same posting to get the full picture:

```bash
# 1. Download spreadsheet summaries
DISPLAY=:10.0 python3 download_applicants.py 91822 50363

# 2. Download individual application documents
DISPLAY=:10.0 python3 download_applications.py 50363 D91822
```

This produces:

```
applicants/D91822/
├── applicants.xls
├── Supplemental Answers for <title>.xls
├── Ron_Foo/
│   └── *.pdf
└── ...
```
