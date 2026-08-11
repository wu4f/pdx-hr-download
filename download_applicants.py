#!/usr/bin/env python3
"""
Download applicants from PSU HR PeopleAdmin (jobs.hrc.pdx.edu/hr).

Usage:
    python3 download_applicants.py 91822          # download posting D91822
    python3 download_applicants.py 91822 50363    # if you know the PA internal ID
    python3 download_applicants.py --list         # list all Admin postings

Downloads land in ./applicants/<position_number>/
Three files per posting:
  - applicants.xls          main applicant list
  - screening_answers.xls   supplemental/screening question answers
  - evaluations.*           evaluator scores (if any)
"""

import asyncio
import argparse
import re
import sys
from pathlib import Path
from playwright.async_api import async_playwright, Page, BrowserContext, Download

BASE_URL = "https://jobs.hrc.pdx.edu"
AUTH_FILE = Path("auth.json")
OUTPUT_DIR = Path("applicants")

# PeopleAdmin position_type_id values
POSITION_TYPES = {1: "Postings", 2: "Admin", 3: "Faculty", 4: "Adjunct"}


# ---------------------------------------------------------------------------
# Session management
# ---------------------------------------------------------------------------

async def ensure_hr_session(page: Page, ctx: BrowserContext) -> None:
    """Navigate to HR admin home, triggering login if the session has expired."""
    await page.goto(BASE_URL + "/hr/", wait_until="networkidle")

    if "sessions/new" in page.url or "shibboleth" in page.url.lower() or "idp." in page.url.lower():
        print("\n" + "=" * 60)
        print("  Browser opened. Complete the HR Admin PSU SSO login.")
        print("  (This is a separate login from the public jobs site.)")
        print("=" * 60 + "\n")
        await page.wait_for_url(
            lambda url: "/hr/" in url and "sessions" not in url,
            timeout=180_000,
        )
        await ctx.storage_state(path=str(AUTH_FILE))
        print("Session saved.\n")


# ---------------------------------------------------------------------------
# Posting lookup: position number (e.g. 91822) → PeopleAdmin internal ID
# ---------------------------------------------------------------------------

async def find_pa_id(page: Page, position_number: str) -> str | None:
    """Search all position type pages for D{position_number} and return the PA posting ID."""
    target_text = f"D{position_number}"
    for type_id in POSITION_TYPES:
        url = f"{BASE_URL}/hr/postings?position_type_id={type_id}&s[k]={position_number}"
        await page.goto(url, wait_until="networkidle")
        # Look for a link whose visible text matches D<number>
        links = await page.query_selector_all("a")
        for link in links:
            text = (await link.inner_text()).strip()
            href = await link.get_attribute("href") or ""
            if text == target_text:
                m = re.search(r"/hr/postings/(\d+)", href)
                if m:
                    pa_id = m.group(1)
                    print(f"Found {target_text} → PeopleAdmin ID {pa_id} (position_type_id={type_id})")
                    return pa_id
    return None


# ---------------------------------------------------------------------------
# Download helpers
# ---------------------------------------------------------------------------

async def download_url(page: Page, url: str, dest: Path) -> bool:
    """Download a URL using the browser session's authenticated cookies."""
    try:
        resp = await page.context.request.get(url, timeout=60_000)
        if not resp.ok:
            print(f"  HTTP {resp.status} for {url}")
            return False
        body = await resp.body()
        # Use filename from Content-Disposition if available
        cd = resp.headers.get("content-disposition", "")
        m = re.search(r'filename=["\']?([^"\';\r\n]+)["\']?', cd)
        filename = m.group(1).strip() if m else dest.name
        out = dest.parent / filename
        out.write_bytes(body)
        print(f"  Saved: {out}  ({out.stat().st_size:,} bytes)")
        return True
    except Exception as e:
        print(f"  Download failed for {url}: {e}")
        return False


async def download_all_for_posting(page: Page, pa_id: str, position_number: str) -> None:
    out_dir = OUTPUT_DIR / f"D{position_number}"
    out_dir.mkdir(parents=True, exist_ok=True)

    apps_base = f"{BASE_URL}/hr/postings/{pa_id}/job_applications"

    # 1. Main applicant list (XLS)
    print(f"\n[1/3] Applicant list → applicants.xls")
    await download_url(
        page,
        f"{apps_base}/search.xls?page=1&s%5Blimit%5D=10000",
        out_dir / "applicants.xls",
    )

    # 2. Screening / supplemental question answers (XLS)
    print(f"[2/3] Screening answers → screening_answers.xls")
    await download_url(
        page,
        f"{BASE_URL}/hr/postings/{pa_id}/supplemental_answers.xls",
        out_dir / "screening_answers.xls",
    )

    # 3. Evaluator / ranking scores (format varies — try XLS then follow redirect)
    print(f"[3/3] Evaluations → evaluations.*")
    await download_url(
        page,
        f"{BASE_URL}/hr/postings/{pa_id}/export_ranking_answers",
        out_dir / "evaluations",
    )

    print(f"\nDone. Files in: {out_dir.resolve()}/")


# ---------------------------------------------------------------------------
# Listing helper
# ---------------------------------------------------------------------------

async def list_admin_postings(page: Page) -> None:
    """Print all postings visible in the Admin position type."""
    await page.goto(f"{BASE_URL}/hr/postings?position_type_id=2", wait_until="networkidle")
    links = await page.query_selector_all("a")
    postings = []
    for link in links:
        href = await link.get_attribute("href") or ""
        text = (await link.inner_text()).strip()
        m = re.search(r"/hr/postings/(\d+)$", href)
        if m and re.match(r"^[A-Z]\d+$", text):
            postings.append((text, m.group(1), href))
    if not postings:
        print("No postings found on Admin tab.")
        return
    print(f"\n{'Position #':<12} {'PA ID':<8} URL")
    print("-" * 60)
    for pos, pa_id, href in postings:
        print(f"{pos:<12} {pa_id:<8} {BASE_URL + href}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def run(args: argparse.Namespace) -> None:
    OUTPUT_DIR.mkdir(exist_ok=True)

    async with async_playwright() as p:
        storage = str(AUTH_FILE) if AUTH_FILE.exists() else None
        browser = await p.chromium.launch(headless=False)
        ctx = await browser.new_context(storage_state=storage, accept_downloads=True)
        page = await ctx.new_page()

        await ensure_hr_session(page, ctx)

        if args.list:
            await list_admin_postings(page)
            await browser.close()
            return

        position_number = args.position_number.lstrip("Dd")  # accept D91822 or 91822

        # Resolve PeopleAdmin internal ID
        if args.pa_id:
            pa_id = args.pa_id
            print(f"Using provided PA ID: {pa_id}")
        else:
            print(f"Looking up position D{position_number}…")
            pa_id = await find_pa_id(page, position_number)
            if not pa_id:
                print(f"Could not find posting D{position_number} in any position type tab.")
                await browser.close()
                sys.exit(1)

        await download_all_for_posting(page, pa_id, position_number)
        await browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("position_number", nargs="?", help="Position number, e.g. 91822 or D91822")
    parser.add_argument("pa_id", nargs="?", help="PeopleAdmin internal posting ID (optional; skip the lookup)")
    parser.add_argument("--list", action="store_true", help="List all Admin postings and exit")
    args = parser.parse_args()

    if not args.list and not args.position_number:
        parser.error("Provide a position number or use --list")

    asyncio.run(run(args))


if __name__ == "__main__":
    main()
