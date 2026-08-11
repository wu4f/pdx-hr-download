#!/usr/bin/env python3
"""
Download all application documents for a PeopleAdmin job posting.

Usage:
    python3 download_applications.py            # downloads posting 50363 (D91822)
    python3 download_applications.py <pa_id>    # any other PeopleAdmin posting ID

For each applicant, downloads Resume, Cover Letter, References, and any other
attached documents into applicants/D<pos_num>/<Last, First>/.
"""

import asyncio
import re
import sys
from pathlib import Path
from playwright.async_api import async_playwright, Page, BrowserContext

BASE_URL = "https://jobs.hrc.pdx.edu"
AUTH_FILE = Path("auth.json")
OUTPUT_DIR = Path("applicants")


async def ensure_hr_session(page: Page, ctx: BrowserContext) -> None:
    await page.goto(BASE_URL + "/hr/", wait_until="networkidle")
    if "sessions/new" in page.url or "shibboleth" in page.url.lower():
        print("Please complete HR admin SSO login in the browser...")
        await page.wait_for_url(
            lambda url: "/hr/" in url and "sessions" not in url, timeout=180_000
        )
        await ctx.storage_state(path=str(AUTH_FILE))
        print("Session saved.\n")


async def get_applicant_rows(page: Page, pa_id: str) -> list[dict]:
    """
    Scrape the job_applications list page and return one dict per applicant
    with their name and a list of {label, url} document links.
    """
    # Request all applicants in one page (limit=10000)
    url = f"{BASE_URL}/hr/postings/{pa_id}/job_applications?s%5Blimit%5D=10000"
    await page.goto(url, wait_until="networkidle")

    applicants = []
    rows = await page.query_selector_all("table tbody tr")

    for row in rows:
        # Applicant name link
        name_link = await row.query_selector("a[href*='/hr/job_applications/'][href$=digits]") or \
                    await row.query_selector("td:first-child a")

        # Get the applicant name and ID from any link matching /hr/job_applications/<id>
        cells = await row.query_selector_all("td")
        app_id = None
        app_name = None
        docs = []

        all_links = await row.query_selector_all("a")
        for link in all_links:
            href = await link.get_attribute("href") or ""
            text = (await link.inner_text()).strip()

            # Applicant profile link  →  /hr/job_applications/366603
            m = re.search(r"/hr/job_applications/(\d+)$", href)
            if m:
                if app_id is None:
                    app_id = m.group(1)
                    app_name = text if text and text != "View Application" else app_name
                elif text and text != "View Application" and app_name is None:
                    app_name = text
                continue

            # Document view link  →  /hr/documents/<id>/view?signature=...
            if "/hr/documents/" in href and "/view" in href:
                full = href if href.startswith("http") else BASE_URL + href
                label = text if text else "document"
                docs.append({"label": label, "url": full})

        if app_id:
            applicants.append({"id": app_id, "name": app_name or f"applicant_{app_id}", "docs": docs})

    return applicants


async def get_name_and_docs_from_application_page(page: Page, app_id: str) -> tuple[str | None, list[dict]]:
    """Scrape name and document links from an individual applicant's application page."""
    await page.goto(f"{BASE_URL}/hr/job_applications/{app_id}", wait_until="networkidle")

    # Extract name from page text using known patterns
    name = None
    body_text = await page.evaluate("document.body.innerText")

    # Pattern 1: "Job application: Roger Pardo-Monahan (Admin)"
    m = re.search(r"Job application:\s+(.+?)\s*\(", body_text)
    if m:
        name = m.group(1).strip()

    # Pattern 2: "Full name:\t<name>" (from the form fields)
    if not name:
        m = re.search(r"Full name:\s+(.+)", body_text)
        if m:
            name = m.group(1).strip()

    docs = []
    links = await page.query_selector_all("a[href*='/hr/documents/']")
    for link in links:
        href = await link.get_attribute("href") or ""
        text = (await link.inner_text()).strip() or "document"
        # Skip bare "View" links — they're HTML pages, not uploaded files
        if text.lower() in ("view", "view application"):
            continue
        if "/view" in href:
            full = href if href.startswith("http") else BASE_URL + href
            docs.append({"label": text, "url": full})
    return name, docs


async def download_doc(ctx, doc: dict, dest_dir: Path, index: int) -> None:
    """Follow a /hr/documents/<id>/view URL and save the underlying file."""
    label = re.sub(r"[^\w\s\-]", "", doc["label"]).strip().replace(" ", "_")

    # The view URL redirects to an S3 presigned URL — follow it
    resp = await ctx.request.get(doc["url"], timeout=60_000)

    # Check if we got a redirect or the file directly
    content_type = resp.headers.get("content-type", "")
    content_disp = resp.headers.get("content-disposition", "")

    # Determine filename
    m = re.search(r'filename=["\']?([^"\';\r\n]+)["\']?', content_disp)
    if m:
        filename = m.group(1).strip()
    else:
        # Guess extension from content-type
        ext_map = {
            "application/pdf": ".pdf",
            "application/msword": ".doc",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
            "text/plain": ".txt",
        }
        ext = ext_map.get(content_type.split(";")[0].strip(), "")
        filename = f"{index:02d}_{label}{ext}"

    body = await resp.body()
    if len(body) < 100:
        # Probably an HTML redirect page — try the URL in the response body
        text = body.decode("utf-8", errors="ignore")
        redirect_m = re.search(r'href=["\']?(https://[^"\'>\s]+)["\']?', text)
        if redirect_m:
            resp2 = await ctx.request.get(redirect_m.group(1), timeout=60_000)
            body = await resp2.body()
            content_disp2 = resp2.headers.get("content-disposition", "")
            m2 = re.search(r'filename=["\']?([^"\';\r\n]+)["\']?', content_disp2)
            if m2:
                filename = m2.group(1).strip()

    out = dest_dir / filename
    # Avoid overwriting if same filename appears twice
    if out.exists():
        stem, suffix = out.stem, out.suffix
        out = dest_dir / f"{stem}_{index}{suffix}"
    out.write_bytes(body)
    print(f"      {filename}  ({len(body):,} bytes)")


async def run(pa_id: str, position_label: str) -> None:
    OUTPUT_DIR.mkdir(exist_ok=True)

    async with async_playwright() as p:
        storage = str(AUTH_FILE) if AUTH_FILE.exists() else None
        browser = await p.chromium.launch(headless=False)
        ctx = await browser.new_context(storage_state=storage, accept_downloads=True)
        page = await ctx.new_page()

        await ensure_hr_session(page, ctx)

        print(f"Fetching applicant list for posting {pa_id}…")
        applicants = await get_applicant_rows(page, pa_id)
        print(f"Found {len(applicants)} applicant(s).\n")

        for i, app in enumerate(applicants, 1):
            # Get name and docs from the individual application page
            page_name, page_docs = await get_name_and_docs_from_application_page(page, app["id"])
            if page_name:
                app["name"] = page_name
            docs = app["docs"] or page_docs

            safe_name = re.sub(r"[^\w\s,\-]", "", app["name"]).strip().replace(" ", "_")
            dest_dir = OUTPUT_DIR / position_label / safe_name
            dest_dir.mkdir(parents=True, exist_ok=True)
            print(f"[{i}/{len(applicants)}] {app['name']}  (app ID {app['id']})")

            if not docs:
                print("    No documents found.")
                continue

            for j, doc in enumerate(docs, 1):
                print(f"    [{j}] {doc['label']}")
                try:
                    await download_doc(ctx, doc, dest_dir, j)
                except Exception as e:
                    print(f"      ERROR: {e}")

        print(f"\nAll done. Files in: {(OUTPUT_DIR / position_label).resolve()}/")
        await browser.close()


if __name__ == "__main__":
    pa_id = sys.argv[1] if len(sys.argv) > 1 else "50363"
    label = sys.argv[2] if len(sys.argv) > 2 else f"PA{pa_id}"
    asyncio.run(run(pa_id, label))
