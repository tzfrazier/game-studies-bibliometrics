"""
fetch_articles.py

This code was vibe coded using Claude 5.0. This code scrapes the International Journal of Game Studies author/article index at:
    https://gamestudies.org/0601/archive/ 
An idiosyncacy of the site is that there is variance amoungst the coverage of each issues index. This variance does not have a relationship to the chronology of journal. To nsure completeness of a scrape to capture the journal's publishing history from 2001-2026, the page selected had everything up to volume 26, issue 3, whcih was targeted seporately.  

Index pages for the journal contain a <dl id="authorlist"> with repeated <dd> entries,
each wrapping a "URI:" label and an <a href="..."> to the article. This
script collects every article URL from that list.

PATCH: Volume 26, Issue 3 (the "2603" issue page) is missing from the
archive list entirely, so this script also fetches
    https://gamestudies.org/2603
directly and parses it using the modern issue-page layout (div.main ->
div.leftaligned / div.rightaligned / div.feature blocks -> the
class="summary" anchor), matching the logic validated in
fetch_articles_modern.py. Those rows are merged in and de-duplicated
against anything already pulled from the archive list.

Intiially, the index page we landed on only had volumes 1-4 listed. 
So, scrapers were written that went to each issues page, 
and scrapped article data from that page into an index. 
That approach involved multiple pings to the gamestudies.org server, 
and so when a significantly more complete index was discovered 
as we were exploring the website we changed tactics 
so that we needed to interact with the site's servers less as we 
built the index for scraping citations from articles. 



OUTPUT:
    data/processed/GS_Index.csv
    Columns: volume, issue, slug, article_url, link_text
"""

import csv
import os
import re
import time
import requests
from bs4 import BeautifulSoup

BASE_URL = "https://gamestudies.org"
ARCHIVE_URL = "https://gamestudies.org/0601/archive/"
PATCH_ISSUE_URL = "https://gamestudies.org/2603"
PATCH_VOLUME = "26"
PATCH_ISSUE = "03"

OUTPUT_PATH = os.path.join("data", "processed", "data/processed/GS_Index.csv")
FIELDNAMES = ["volume", "issue", "slug", "article_url", "link_text"]

REQUEST_DELAY_SECONDS = 3.0
HEADERS = {
    "User-Agent": "GameStudiesBibliometricsResearch/1.0 "
                  "(contact: TZFRAZIE@uncg.edu)"
}

# Matches .../XXYY/slug/index.html and .../XXYY/articles/slug/index.html
SLUG_PATTERN = re.compile(r"/(\d{4})/(?:articles/)?([^/]+)/index\.html")

ARTICLE_BLOCK_CLASSES = ["leftaligned", "rightaligned", "feature"]


def fetch_html(url):
    """GET a page and return parsed soup, or None on failure."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=30)
    except requests.RequestException as exc:
        print(f"  ERROR fetching {url}: {exc}")
        return None
    finally:
        time.sleep(REQUEST_DELAY_SECONDS)

    if resp.status_code == 404:
        print(f"  404 Not Found: {url}")
        return None
    if resp.status_code != 200:
        print(f"  Unexpected status {resp.status_code} for {url}")
        return None

    return BeautifulSoup(resp.text, "html.parser")


def extract_vol_issue_slug(article_url):
    """Pull volume/issue/slug from an article URL, if it matches the
    standard /XXYY/slug/index.html convention."""
    match = SLUG_PATTERN.search(article_url)
    if not match:
        return "", "", ""
    code, slug = match.group(1), match.group(2)
    return code[:2], code[2:], slug


def scrape_archive_list():
    """Scrape the dl#authorlist on the full-site archive page."""
    print(f"Fetching archive list: {ARCHIVE_URL}")
    soup = fetch_html(ARCHIVE_URL)
    if soup is None:
        print("  Could not load archive page.")
        return []

    dl = soup.find("dl", id="authorlist")
    if dl is None:
        print("  WARNING: <dl id=\"authorlist\"> not found on page.")
        return []

    rows = []
    for dd in dl.find_all("dd"):
        anchor = dd.find("a", href=True)
        if anchor is None:
            continue
        article_url = requests.compat.urljoin(BASE_URL, anchor["href"])
        volume, issue, slug = extract_vol_issue_slug(article_url)
        rows.append({
            "volume": volume,
            "issue": issue,
            "slug": slug,
            "article_url": article_url,
            "link_text": anchor.get_text(strip=True),
        })

    print(f"  Found {len(rows)} entries in authorlist.")
    return rows


def scrape_modern_issue(issue_url, volume, issue):
    """Parse a modern-format issue page (div.main -> article blocks)."""
    print(f"Fetching patch issue page: {issue_url}")
    soup = fetch_html(issue_url)
    if soup is None:
        print("  Could not load patch issue page.")
        return []

    main_div = soup.find("div", class_="main")
    search_root = main_div if main_div is not None else soup

    blocks = search_root.find_all(
        "div",
        class_=lambda c: c is not None and any(
            cls in (c if isinstance(c, list) else c.split())
            for cls in ARTICLE_BLOCK_CLASSES
        ),
    )

    rows = []
    for block in blocks:
        anchor = block.find("a", class_="summary")
        if anchor is None:
            anchor = block.find("a", href=True)
        if anchor is None or not anchor.get("href"):
            continue

        article_url = requests.compat.urljoin(issue_url, anchor["href"])
        _, _, slug = extract_vol_issue_slug(
            requests.compat.urljoin(BASE_URL, f"/{volume}{issue}/" + anchor["href"])
        )
        if not slug:
            slug_match = re.search(r"articles/([^/]+)/", anchor["href"])
            slug = slug_match.group(1) if slug_match else ""

        rows.append({
            "volume": volume,
            "issue": issue,
            "slug": slug,
            "article_url": article_url,
            "link_text": anchor.get_text(strip=True),
        })

    print(f"  Found {len(rows)} articles on patch issue page.")
    return rows


def write_csv(rows):
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} rows to {OUTPUT_PATH}")


def main():
    archive_rows = scrape_archive_list()
    patch_rows = scrape_modern_issue(PATCH_ISSUE_URL, PATCH_VOLUME, PATCH_ISSUE)

    existing_urls = {row["article_url"] for row in archive_rows}
    new_patch_rows = [r for r in patch_rows if r["article_url"] not in existing_urls]
    skipped = len(patch_rows) - len(new_patch_rows)

    all_rows = archive_rows + new_patch_rows
    # de-dupe overall, just in case
    seen = set()
    deduped_rows = []
    for row in all_rows:
        if row["article_url"] in seen:
            continue
        seen.add(row["article_url"])
        deduped_rows.append(row)

    print(f"Patched in {len(new_patch_rows)} new rows from 2603 "
          f"({skipped} already present).")
    print(f"Total rows: {len(deduped_rows)}")

    if not deduped_rows:
        print("No rows scraped -- nothing written.")
        return

    write_csv(deduped_rows)


if __name__ == "__main__":
    main()
