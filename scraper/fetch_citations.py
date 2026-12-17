"""
Citation scraper driven by data/processed/GS_Index.csv.
This code was vibecoded with Claude 5.0. The code uses the index file
as a check list to pull citations from each article published by 
Game Studies: the international journal of
computer game research published from 2006-2026. Prior to Volume 6, 
the journal used a method which did not standarize citations in a way
which is easily scrapable. By which we mean that articles each use a fomrating
convention which seems determined by the authors not, the journal CMS, 
which means that there is a high degree of heterogenity with
how the references are marked up in HTML. 

Setting asside volumes 1-5, this produces a collection of
 20 years of citations from this journal. That range is
significant. The researchers may use other techniques
to scrape or collect these citations at a later date. 

For each indexed article (volume, issue, slug, article_url):
  - fetch the article page
  - find div#article
  - locate the <h3> whose text is "References"
  - walk its <p> siblings (each one = one citation) until the div ends
  - preserve inline <em> tags in the citation text (don't flatten to plain text)
  - write one row per citation: volume, issue, slug, citation

Full run: processes every row in the index (execpt those from volumes 1-5). Keeps a 3-second
delay between article requests.
"""

import csv
import time
import requests
from bs4 import BeautifulSoup

INDEX_CSV = "data/processed/GS_Index.csv"
OUTPUT_CSV = "data/processed/citations.csv"

REQUEST_DELAY_SECONDS = 3.0
HEADERS = {
    "User-Agent": "GameStudiesBibliometricsBot/0.1 (research project; contact: TZFRAZIE@uncg.edu)"
}


def read_index_rows(path, min_volume=6):
    """Read volume/issue/slug/article_url rows from the index CSV, skipping volumes < min_volume."""
    rows = []
    skipped = 0
    with open(path, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            volume = row.get("volume", "").strip()
            issue = row.get("issue", "").strip()
            slug = row.get("slug", "").strip()
            url = row.get("article_url", "").strip()
            if not url:
                continue

            # Skip volumes before standardization (volumes 1-5)
            try:
                vol_num = int(volume)
                if vol_num < min_volume:
                    skipped += 1
                    continue
            except ValueError:
                pass  # keep rows with unparseable volume rather than drop them

            rows.append({"volume": volume, "issue": issue, "slug": slug, "article_url": url})

    print(f"Skipped {skipped} rows from volumes before {min_volume}.")
    return rows


def inner_html_with_em(p_tag):
    """
    Return the citation text with inline <em> tags preserved
    (e.g. "... <em>Age of Wonders 4</em> ...") rather than stripped
    to plain text.
    """
    return p_tag.decode_contents().strip()


def scrape_citations(article_url):
    """Fetch an article page and return a list of citation strings (with <em> preserved)."""
    resp = requests.get(article_url, headers=HEADERS, timeout=20)
    if resp.status_code != 200:
        print(f"  WARNING: status {resp.status_code} for {article_url} — skipping")
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    article_div = soup.find("div", id="article")
    if article_div is None:
        print(f"  WARNING: no div#article found at {article_url}")
        return []

    # find the References <h3>
    references_h3 = None
    for h3 in article_div.find_all("h3"):
        if h3.get_text(strip=True).lower() == "references":
            references_h3 = h3
            break

    if references_h3 is None:
        print(f"  WARNING: no References <h3> found at {article_url}")
        return []

    for sibling in references_h3.find_next_siblings():
        # Stop as soon as the next section heading appears. Section order
        # is not consistent across articles (e.g. some put Endnotes after
        # References instead of before), so without this the loop would
        # keep walking into the next section's <p> tags and scrape
        # footnotes/endnotes as if they were references.
        if sibling.name == "h3":
            break
        if sibling.name == "p":
            text = inner_html_with_em(sibling)
            if text:
                citations.append(text)

    return citations


def main():
    index_rows = read_index_rows(INDEX_CSV)
    print(f"Loaded {len(index_rows)} article(s) from {INDEX_CSV}")

    all_rows = []
    for i, entry in enumerate(index_rows, start=1):
        print(f"[{i}/{len(index_rows)}] Scraping {entry['article_url']} "
              f"(vol={entry['volume']}, issue={entry['issue']}, slug={entry['slug']})")

        citations = scrape_citations(entry["article_url"])
        print(f"  -> {len(citations)} citation(s) found")

        for citation in citations:
            all_rows.append({
                "volume": entry["volume"],
                "issue": entry["issue"],
                "slug": entry["slug"],
                "citation": citation,
            })

        time.sleep(REQUEST_DELAY_SECONDS)

    with open(OUTPUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["volume", "issue", "slug", "citation"])
        writer.writeheader()
        writer.writerows(all_rows)

    print(f"\nDone. Wrote {len(all_rows)} citation rows to {OUTPUT_CSV}")


if __name__ == "__main__":
    main()
