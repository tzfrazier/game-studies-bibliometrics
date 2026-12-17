"""
This scraper is driven by data/processed/GS_Index.csv.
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

For each indexed article (volume, issue, slug, article_url), in ONE page fetch:
  - find div#article
      - <h2> = title (em tags preserved, e.g. embedded game titles)
      - <h3>Abstract</h3> (substring match) -> following <p> siblings:
          the first <p> = abstract; if a subsequent consecutive <p>'s text
          starts with "Keywords" it is captured separately as keywords.
          Stops at the next <h3> (e.g. "Introduction") or end of <p> run.
          Not every article has an Introduction <h3> immediately after —
          that's fine, we only ever consume the abstract/keywords <p> run.
      - <h3>References</h3> (substring match, case-insensitive) -> walk <p>
        siblings (each = one citation) until the next <h3> or div end
  - find div#metainfo (author block, sits just before div#main)
      - one or more <h4> = author name(s); the article may have multiple
        authors, each with their own name + bio block in sequence
      - each author's bio text runs until the next <h4> (or end of div);
        a "Contact information:" marker (if present) splits bio from
        contact_info; em tags are preserved in both

Writes three CSVs from a single pass per article (same volume/issue/slug
append pattern as citations.csv):
  - data/processed/citations.csv     (one row per citation)
  - data/processed/article_info.csv  (one row per article: title/abstract/keywords)
  - data/processed/gs_author.csv     (one row per author: name/bio/contact)

Skips volumes < MIN_VOLUME (references aren't standardized before volume 6).
Keeps a 3-second delay between article requests. Full run: no article limit.
Setting asside volumes 1-5, this produces a collection of 20 years of 
citations from this journal. That range is significant. The researchers
may use other techniques to scrape or collect these citations at a later date. 
"""

import csv
import re
import time
import requests
from bs4 import BeautifulSoup

INDEX_CSV = "data/processed/GS_Index.csv"
CITATIONS_OUTPUT_CSV = "data/processed/citations.csv"
ARTICLE_INFO_OUTPUT_CSV = "data/processed/article_info.csv"
AUTHOR_OUTPUT_CSV = "data/processed/gs_author.csv"

REQUEST_DELAY_SECONDS = 3.0
HEADERS = {
    "User-Agent": "GameStudiesBibliometricsBot/0.1 (research project; contact: TZFRAZIE@uncg.edu)"
}

# References aren't standardized before volume 6 — skip volumes 1-5 entirely.
MIN_VOLUME = 6

CONTACT_MARKER_RE = re.compile(r"(?i)contact information:?")
EDGE_BR_RE = re.compile(r"(?i)^(\s|<br\s*/?>|</br>)+|(\s|<br\s*/?>|</br>)+$")


def read_index_rows(path):
    """Read volume/issue/slug/article_url rows from the index CSV.

    Skips any row whose volume is below MIN_VOLUME (volumes 1-5 predate
    standardized reference lists, so they aren't scraped at all).
    """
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

            try:
                volume_num = int(volume)
            except ValueError:
                volume_num = None

            if volume_num is not None and volume_num < MIN_VOLUME:
                skipped += 1
                continue

            rows.append({"volume": volume, "issue": issue, "slug": slug, "article_url": url})

    if skipped:
        print(f"Skipped {skipped} article(s) from volumes before {MIN_VOLUME} "
              f"(non-standardized references)")

    return rows


def inner_html(tag):
    """Return a tag's inner HTML with inline tags like <em> preserved
    (rather than flattened to plain text via get_text())."""
    return tag.decode_contents().strip()


def clean_edges(html_fragment):
    """Strip leading/trailing whitespace and stray <br>/</br> tags."""
    text = html_fragment
    prev = None
    while prev != text:
        prev = text
        text = EDGE_BR_RE.sub("", text)
    return text.strip()


def extract_title_abstract_keywords(article_div):
    """Pull title, abstract, and keywords from one article page."""
    title = ""
    h2 = article_div.find("h2")
    if h2 is not None:
        title = inner_html(h2)

    abstract = ""
    keywords = ""
    for h3 in article_div.find_all("h3"):
        if h3.get_text(strip=True).lower() == "abstract":
            abstract_parts = []
            for sibling in h3.find_next_siblings():
                if sibling.name != "p":
                    break
                text = sibling.get_text(strip=True)
                if text.lower().startswith("keywords"):
                    kw_html = inner_html(sibling)
                    # Strip a leading "Keywords:" (or similar) label.
                    keywords = re.sub(r"(?i)^\s*<strong>\s*keywords:?\s*</strong>\s*",
                                       "", kw_html).strip()
                    if keywords == kw_html:
                        keywords = re.sub(r"(?i)^\s*keywords:?\s*", "", kw_html).strip()
                else:
                    html = inner_html(sibling)
                    if html:
                        abstract_parts.append(html)
            abstract = "\n".join(abstract_parts)
            break

    return title, abstract, keywords


def extract_authors(soup):
    """Pull one or more (name, bio, contact_info) tuples from div#metainfo."""
    authors = []
    metainfo = soup.find("div", id="metainfo")
    if metainfo is None:
        return authors

    current_name = None
    current_parts = []

    def flush():
        if current_name is None:
            return
        bio_raw = "".join(str(c) for c in current_parts).strip()
        pieces = CONTACT_MARKER_RE.split(bio_raw, maxsplit=1)
        if len(pieces) == 2:
            bio = clean_edges(pieces[0])
            contact = clean_edges(pieces[1])
        else:
            bio = clean_edges(bio_raw)
            contact = ""
        authors.append({"author_name": current_name, "author_bio": bio, "contact_info": contact})

    for child in metainfo.children:
        if getattr(child, "name", None) == "h4":
            flush()
            current_name = child.get_text(strip=True)
            current_parts = []
        else:
            current_parts.append(child)
    flush()

    return authors


def scrape_article(article_url):
    """Fetch an article page once; return (title_abstract_kw, authors, citations)."""
    resp = requests.get(article_url, headers=HEADERS, timeout=20)
    if resp.status_code != 200:
        print(f"  WARNING: status {resp.status_code} for {article_url} — skipping")
        return None, [], []

    # Parse raw bytes (not resp.text) so BeautifulSoup/UnicodeDammit sniffs
    # the page's own declared charset (<meta charset=UTF-8>) instead of
    # trusting requests' header-based guess, which was producing mojibake
    # (e.g. "Â" from misdecoded non-breaking spaces) on some pages.
    soup = BeautifulSoup(resp.content, "html.parser")
    article_div = soup.find("div", id="article")
    if article_div is None:
        print(f"  WARNING: no div#article found at {article_url}")
        return None, [], []

    title, abstract, keywords = extract_title_abstract_keywords(article_div)
    authors = extract_authors(soup)

    # find the References <h3>
    references_h3 = None
    for h3 in article_div.find_all("h3"):
        if "reference" in h3.get_text(strip=True).lower():
            references_h3 = h3
            break

    citations = []
    if references_h3 is None:
        print(f"  WARNING: no References <h3> found at {article_url}")
    else:
        # Walk every sibling from References to the end of the div, but
        # toggle collection on/off based on which section heading we're
        # currently under:
        #   - References, Ludography, Filmography (anything that isn't
        #     Endnotes/Footnotes) -> collect <p> siblings as citations
        #   - Endnotes/Footnotes -> skip <p> siblings entirely
        # This handles articles where Endnotes sits between References
        # and Ludography/Filmography, without assuming a fixed section
        # order across articles.
        collecting = True
        for sibling in references_h3.find_next_siblings():
            if sibling.name == "h3":
                heading_text = sibling.get_text(strip=True).lower()
                if "endnote" in heading_text or "footnote" in heading_text:
                    collecting = False
                else:
                    collecting = True
                continue
            if sibling.name == "p" and collecting:
                text = inner_html(sibling)
                if text:
                    citations.append(text)

    return {"title": title, "abstract": abstract, "keywords": keywords}, authors, citations


def main():
    index_rows = read_index_rows(INDEX_CSV)
    print(f"Loaded {len(index_rows)} article(s) from {INDEX_CSV}")

    article_info_rows = []
    author_rows = []
    citation_rows = []

    for i, entry in enumerate(index_rows, start=1):
        print(f"[{i}/{len(index_rows)}] Scraping {entry['article_url']} "
              f"(vol={entry['volume']}, issue={entry['issue']}, slug={entry['slug']})")

        info, authors, citations = scrape_article(entry["article_url"])

        if info is not None:
            article_info_rows.append({
                "volume": entry["volume"],
                "issue": entry["issue"],
                "slug": entry["slug"],
                "title": info["title"],
                "abstract": info["abstract"],
                "keywords": info["keywords"],
            })

        for author in authors:
            author_rows.append({
                "volume": entry["volume"],
                "issue": entry["issue"],
                "slug": entry["slug"],
                "author_name": author["author_name"],
                "author_bio": author["author_bio"],
                "contact_info": author["contact_info"],
            })

        print(f"  -> {len(citations)} citation(s), {len(authors)} author(s) found")
        for citation in citations:
            citation_rows.append({
                "volume": entry["volume"],
                "issue": entry["issue"],
                "slug": entry["slug"],
                "citation": citation,
            })

        time.sleep(REQUEST_DELAY_SECONDS)

    with open(ARTICLE_INFO_OUTPUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["volume", "issue", "slug", "title", "abstract", "keywords"])
        writer.writeheader()
        writer.writerows(article_info_rows)

    with open(AUTHOR_OUTPUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["volume", "issue", "slug", "author_name", "author_bio", "contact_info"])
        writer.writeheader()
        writer.writerows(author_rows)

    with open(CITATIONS_OUTPUT_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["volume", "issue", "slug", "citation"])
        writer.writeheader()
        writer.writerows(citation_rows)

    print(f"\nDone. Wrote {len(article_info_rows)} article_info rows to {ARTICLE_INFO_OUTPUT_CSV}")
    print(f"Wrote {len(author_rows)} author rows to {AUTHOR_OUTPUT_CSV}")
    print(f"Wrote {len(citation_rows)} citation rows to {CITATIONS_OUTPUT_CSV}")


if __name__ == "__main__":
    main()
