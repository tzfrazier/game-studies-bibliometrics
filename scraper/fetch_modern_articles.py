"""
fetch_articles_modern.py

Full modern-format article-target scraper for gamestudies.org.
Covers volumes 6 through 27, iterating issues 01, 02, 03... within
each volume until the server returns a 404 (which marks the end of
that volume's issues).

URL convention: /XXYY where XX = volume (zero-padded, e.g. "06"),
YY = issue (zero-padded, e.g. "01"). Volumes don't have a consistent
number of issues, hence the 404-driven loop.

PAGE LAYOUT (validated against /0601 in test_fetch_articles_modern_0601.py):
    Articles for an issue are listed inside an outer wrapper div.main.
    Each article is one of three block variants: div.leftaligned,
    div.rightaligned, or div.feature. Example:

        <div class="leftaligned">
            <a href="articles/hines/index.html" class="summary">Racecraft
                à la Carte: Fantasy Assemblages in <em>Age of Wonders 4</em></a>
            <p><small><em>by </em>Mark Hines</small></p>
            Age of Wonders 4, a 4X strategy game, ...
            <a href="articles/hines/index.html">[more]</a>
        </div>

    We take the href from the class="summary" anchor (falling back to
    the block's first anchor) as the article URL, and its text as
    link_text.

OUTPUT:
    This scraper APPENDS its rows onto the same CSV produced by the
    legacy scraper (fetch_articles.py): data/processed/article_targets_legacy.csv
    Columns: volume, issue, slug, article_url, link_text

    If that file doesn't exist yet, it's created fresh with a header.
    If it does exist, existing article_url values are loaded first so
    re-running this script doesn't create duplicate rows (e.g. if you
    re-run after a partial failure or to pick up newly published issues).

This script only builds the target list (article URLs) -- a separate
citation scraper will later visit each article_url to pull references.
"""

import csv
import re
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://gamestudies.org/"

FIRST_VOLUME = 6
LAST_VOLUME = 27   # inclusive
MAX_ISSUES_PER_VOLUME = 50  # safety cap in case 404 detection ever fails

# Shared with the legacy scraper -- modern results are appended here.
OUTPUT_PATH = Path("data/processed/article_targets_legacy.csv")

ARTICLE_HREF_PATTERN = re.compile(r"articles/(?P<slug>[^/]+)/index\.html$")
ARTICLE_BLOCK_CLASSES = ("leftaligned", "rightaligned", "feature")

HEADERS = {
    "User-Agent": "game-studies-bibliometrics-research-bot/0.1 "
                  "(contact: TZFRAZIE@uncg.edu; academic research use)"
}
REQUEST_DELAY_SECONDS = 3.0  # polite delay between every HTTP request


def fetch_issue_html(url: str):
    """
    Returns (html, status_code). Returns (None, 404) when the issue
    doesn't exist. Raises for any other unexpected HTTP error so a
    transient server problem doesn't get silently treated as "end of
    volume".
    """
    resp = requests.get(url, headers=HEADERS, timeout=30)
    if resp.status_code == 404:
        return None, 404
    resp.raise_for_status()
    return resp.text, resp.status_code


def parse_issue_articles(html: str, page_url: str, volume: str, issue: str):
    soup = BeautifulSoup(html, "html.parser")

    main_div = soup.find("div", class_="main")
    search_root = main_div if main_div is not None else soup

    blocks = search_root.find_all(
        "div",
        class_=lambda c: c in ARTICLE_BLOCK_CLASSES if c else False,
    )

    seen = set()
    results = []

    for block in blocks:
        summary_a = block.find("a", class_="summary", href=True)
        if summary_a is None:
            summary_a = block.find("a", href=True)
        if summary_a is None:
            continue

        href = summary_a["href"].strip()
        article_url = urljoin(page_url + "/", href)

        if article_url in seen:
            continue
        seen.add(article_url)

        slug_match = ARTICLE_HREF_PATTERN.search(href)
        slug = slug_match.group("slug") if slug_match else ""

        results.append({
            "volume": volume,
            "issue": issue,
            "slug": slug,
            "article_url": article_url,
            "link_text": summary_a.get_text(strip=True),
        })

    return results


FIELDNAMES = ["volume", "issue", "slug", "article_url", "link_text"]


def load_existing_urls(output_path: Path = OUTPUT_PATH) -> set:
    """
    Returns the set of article_url values already present in the target
    CSV, so appending doesn't create duplicate rows on re-run. Returns
    an empty set if the file doesn't exist yet.
    """
    if not output_path.exists():
        return set()

    with output_path.open("r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        return {row["article_url"] for row in reader if row.get("article_url")}


def append_csv(rows, output_path: Path = OUTPUT_PATH):
    """
    Appends rows to output_path, writing a header first only if the
    file doesn't already exist. Rows whose article_url is already in
    the file are skipped (de-dupe across runs / across scrapers).
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    existing_urls = load_existing_urls(output_path)
    file_exists = output_path.exists()

    new_rows = [r for r in rows if r["article_url"] not in existing_urls]
    skipped = len(rows) - len(new_rows)

    with output_path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        if not file_exists:
            writer.writeheader()
        writer.writerows(new_rows)

    if skipped:
        print(f"Skipped {skipped} row(s) already present in {output_path}")

    return new_rows


def scrape_all_volumes():
    all_rows = []

    for vol_num in range(FIRST_VOLUME, LAST_VOLUME + 1):
        volume = f"{vol_num:02d}"
        found_any_issue = False

        for issue_num in range(1, MAX_ISSUES_PER_VOLUME + 1):
            issue = f"{issue_num:02d}"
            issue_url = urljoin(BASE_URL, f"{volume}{issue}")

            html, status = fetch_issue_html(issue_url)
            time.sleep(REQUEST_DELAY_SECONDS)

            if status == 404:
                # end of this volume's issues
                break

            found_any_issue = True
            rows = parse_issue_articles(html, issue_url, volume, issue)

            if not rows:
                print(
                    f"WARNING: 0 article links extracted from {issue_url} "
                    "-- page fetched OK but markup didn't match expected "
                    "div.main / block classes / a.summary structure."
                )

            print(f"Volume {volume}, Issue {issue}: {len(rows)} articles ({issue_url})")
            all_rows.extend(rows)

        if not found_any_issue:
            print(f"Volume {volume}: no issues found (issue 01 returned 404).")

    return all_rows


def main():
    rows = scrape_all_volumes()
    written = append_csv(rows)
    print(
        f"\nAppended {len(written)} new article targets to {OUTPUT_PATH} "
        f"(scraped {len(rows)} total this run)"
    )


if __name__ == "__main__":
    main()
