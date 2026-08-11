# PSU HR Job Posting Downloader

Scripts for downloading applicant data from Portland State University's PeopleAdmin ATS at `jobs.hrc.pdx.edu`.

## Prerequisites

- Python 3.10+
- `pip install playwright && python3 -m playwright install chromium`
- An X display (set `DISPLAY` env var) — the browser must be visible for SSO login
- PSU HR admin credentials (separate from the public applicant-facing site)

## Authentication

The site has **two separate logins**:

| Interface | URL | Used for |
|-----------|-----|----------|
| Public (applicant-facing) | `jobs.hrc.pdx.edu/postings/` | Job seekers; not used here |
| HR admin | `jobs.hrc.pdx.edu/hr/` | Managing postings and applicants |

Both use PSU Shibboleth SSO + Duo 2FA. A Chromium window opens automatically; complete the login there and the script continues. The session is saved to `auth.json` and reused on future runs until it expires.

## ID mapping

PeopleAdmin uses two different ID systems:

- **Position number** — the human-readable department number shown in the HR admin UI, e.g. `D91822`. This is what you see when browsing postings.
- **PA (PeopleAdmin) internal ID** — the numeric ID in the URL, e.g. `50363` in `/hr/postings/50363`. Required by the API endpoints.

`download_applicants.py` can look up the PA ID from a position number automatically, or you can supply both to skip the lookup.

## Scripts

### `download_applicants.py` — spreadsheet exports

Downloads up to three XLS files summarising all applicants for a posting:

1. `applicants.xls` — full applicant list (name, status, submitted date, etc.)
2. `Supplemental Answers for <title>.xls` — screening/supplemental question answers
3. `evaluations.*` — evaluator/ranking scores (only present if scoring has begun)

**Usage:**

```bash
# Look up PA ID automatically, then download
DISPLAY=:10.0 python3 download_applicants.py 91822

# Faster: supply the PA ID directly to skip the search
DISPLAY=:10.0 python3 download_applicants.py 91822 50363

# List all Admin-type postings visible to this account
DISPLAY=:10.0 python3 download_applicants.py --list
```

Output lands in `applicants/D<position_number>/`.

**Key internals:**

- `ensure_hr_session()` — opens `/hr/`, detects SSO redirect, waits for login, saves `auth.json`
- `find_pa_id()` — searches all four position-type tabs (Postings / Admin / Faculty / Adjunct) for the `D<number>` link and extracts the PA ID from the href
- `download_url()` — uses `context.request.get()` (authenticated browser session cookies) to fetch files directly; reads `Content-Disposition` for the real filename

---

### `download_applications.py` — individual PDF documents

For each applicant, visits their application page and downloads every uploaded document (Resume, Cover Letter, Professional References, etc.) as a PDF.

**Usage:**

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

**Key internals:**

- `get_applicant_rows()` — scrapes `job_applications?s[limit]=10000` to get all applicant IDs in one request
- `get_name_and_docs_from_application_page()` — visits each `/hr/job_applications/<id>` page; extracts the applicant name via regex on `"Job application: <name> (<type>)"` in the page text; collects document links (`/hr/documents/<id>/view?signature=...`); skips bare "View" links which are HTML pages rather than uploaded files
- `download_doc()` — fetches each document URL with the authenticated session; uses `Content-Disposition` for the filename; falls back to content-type → extension mapping; handles small responses that may be redirect pages

## Output directory

Both scripts write to `./applicants/` relative to the working directory. Running both for the same posting produces:

```
applicants/D91822/
├── applicants.xls
├── Supplemental Answers for <title>.xls
├── Roger_Pardo-Monahan/
│   └── *.pdf
└── ...
```

## Extending

- To support Faculty or Adjunct position types in `download_applicants.py --list`, change `position_type_id=2` in `list_admin_postings()` to the desired type ID (1=Postings, 2=Admin, 3=Faculty, 4=Adjunct).
- `find_pa_id()` already searches all four types, so lookup works for any posting type.
- Document signatures in `/hr/documents/<id>/view?signature=...` URLs are time-limited; always fetch them within the same authenticated browser session.
