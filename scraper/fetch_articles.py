"""
scraper/fetch_articles.py

Builds the TARGET LIST of article URLs from gamestudies.org/archive.html.

This covers the OLDER volumes, which use the URL pattern:
    <volumeissue>/<slug>/index.html
    e.g. 0101/bringsjord/index.html  -> volume 01, issue 01
         2603/some-author/index.html -> volume 26, issue 03

A separate scraper (fetch_articles_modern.py, to be written later) will
handle newer volumes that use a different, standardized page layout.

Output: data/processed/article_targets_legacy.csv
Columns: volume, issue, slug, article_url, link_text

NOTE ON SELECTORS:
archive.html is built with older table-based layout, but the actual
list of article links we want lives in a <dl> (definition list) that
immediately follows an HTML COMMENT marking the section header, e.g.:

    <!-- <h3>List</h3> -->
    <dl>
        <dt>...</dt>
        <dd><a href="0101/bringsjord/index.html">Some Title</a></dd>
        <dd><a href="0101/other-author/index.html">Other Title</a></dd>
        ...
    </dl>

The archive page contains several <dl> lists; we specifically want
the one that comes right after that commented-out "List" header. Since
the header is inside an HTML comment, BeautifulSoup parses it as a
Comment node (not a tag), so we scan Comment nodes for one whose text
matches "<h3>List</h3>" and then walk forward to the next real <dl>
sibling. From that <dl>, every <dd><a href="..."> is one article link
-- we stop once that list ends (no more <dd> tags / list boundary).

If a first real run turns up unexpected misses or false positives
(e.g. the comment text differs slightly, or there's whitespace inside
the comment), inspect the printed warning and adjust MARKER_PATTERN.
"""

import csv
import re
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup, Comment

BASE_URL = "https://gamestudies.org/"
ARCHIVE_URL = urljoin(BASE_URL, "archive.html")

OUTPUT_PATH = Path("data/processed/article_targets_legacy.csv")

# Matches the commented-out section header marking the list we want,
# e.g. "<!-- <h3>List</h3> -->". Tolerant of whitespace variations.
MARKER_PATTERN = re.compile(r"<h3>\s*List\s*</h3>", re.IGNORECASE)

# Optional: legacy URLs look like "0101/bringsjord/index.html"
# (volume+issue code, slug, index.html). Used only to enrich the CSV
# with volume/issue/slug columns when the href matches; if it doesn't
# match, those columns are left blank rather than dropping the row.
LEGACY_HREF_PATTERN = re.compile(
    r"(?:^|/)(?P<code>\d{4})/(?P<slug>[^/]+)/index\.html$"
)

HEADERS = {
    "User-Agent": "game-studies-bibliometrics-research-bot/0.1 "
                  "(contact: TZFRAZIE@uncg.edu; academic research use)"
}
REQUEST_DELAY_SECONDS = 1.0  # be polite to the server


def fetch_archive_html(url: str = ARCHIVE_URL) -> str:
    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    return resp.text


def find_target_list(soup: BeautifulSoup):
    """
    Locate the <dl> that immediately follows the commented-out
    "<h3>List</h3>" marker. Returns the <dl> tag, or None if not found.
    """
    comments = soup.find_all(string=lambda s: isinstance(s, Comment))
    marker_comment = None
    for c in comments:
        if MARKER_PATTERN.search(c):
            marker_comment = c
            break

    if marker_comment is None:
        return None

    # Walk forward through siblings from the comment until we hit the
    # next <dl> tag (skipping whitespace/other nodes in between).
    node = marker_comment
    while node is not None:
        node = node.find_next(True)  # next tag of any kind
        if node is not None and node.name == "dl":
            return node
        # Stop if we've wandered into a clearly different section
        # (another <h3>) without finding a <dl> -- avoids runaway scans.
        if node is not None and node.name == "h3":
            return None

    return None


def parse_article_links(html: str, page_url: str = ARCHIVE_URL):
    """
    Find the target <dl> list (the one following the commented-out
    "<h3>List</h3>" marker) and extract the href from every <a> tag
    nested inside a <dd> in that list, stopping once the list ends.

    Returns a de-duped list of dicts: volume, issue, slug, article_url,
    link_text. volume/issue/slug are populated only when the href
    matches the legacy URL shape; otherwise left as empty strings.
    """
    soup = BeautifulSoup(html, "html.parser")
    target_list = find_target_list(soup)

    if target_list is None:
        print(
            "WARNING: could not find the commented '<h3>List</h3>' "
            "marker or its following <dl>. No rows will be produced. "
            "Inspect archive.html manually and adjust MARKER_PATTERN."
        )
        return []

    seen = set()
    results = []

    # Only <dd> children of this specific <dl> -- this is what makes us
    # stop at the list boundary rather than scanning the whole page.
    for dd_tag in target_list.find_all("dd", recursive=False):
        a_tag = dd_tag.find("a", href=True)
        if a_tag is None:
            continue

        href = a_tag["href"].strip()
        article_url = urljoin(page_url, href)

        if article_url in seen:
            continue
        seen.add(article_url)

        match = LEGACY_HREF_PATTERN.search(href)
        if match:
            code = match.group("code")
            volume, issue, slug = code[:2], code[2:], match.group("slug")
        else:
            volume = issue = slug = ""

        results.append({
            "volume": volume,
            "issue": issue,
            "slug": slug,
            "article_url": article_url,
            "link_text": a_tag.get_text(strip=True),
        })

    return results


def write_csv(rows, output_path: Path = OUTPUT_PATH):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["volume", "issue", "slug", "article_url", "link_text"]
    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main():
    html = fetch_archive_html()
    time.sleep(REQUEST_DELAY_SECONDS)
    rows = parse_article_links(html)

    if not rows:
        print(
            "WARNING: 0 article links were extracted. Either the "
            "commented '<h3>List</h3>' marker wasn't found, or its "
            "<dl> had no <dd><a href=...> entries. Inspect the page "
            "manually and adjust MARKER_PATTERN."
        )

    # volume/issue/slug may be blank for hrefs that don't match the
    # legacy pattern, so fall back to sorting by URL to keep output
    # deterministic either way.
    rows.sort(key=lambda r: (r["volume"], r["issue"], r["slug"], r["article_url"]))
    write_csv(rows)
    print(f"Wrote {len(rows)} article targets to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
