"""
Converts the citations CSV (volume, issue, slug, citation) into a two-column
edge list suitable for import into Gephi.

Input columns expected: volume, issue, slug, citation
Output columns: Node_1, Node_2
    Node_1 = combined "volume-issue-slug" identifying the citing article
    Node_2 = the citation text (the cited work) -- preserved as-is, including
             any <em> tags from the scraper, since this is prep data rather
             than a rendered display.

Usage:
    python build_citation_edgelist.py [input_csv] [output_csv]

Defaults:
    input_csv  = data/processed/citations.csv
    output_csv = data/processed/citation_edgelist.csv
"""

import csv
import sys
from pathlib import Path

DEFAULT_INPUT = Path("data/processed/citations.csv")
DEFAULT_OUTPUT = Path("data/processed/citation_edgelist.csv")


def build_node_1(volume, issue, slug):
    """Combine volume/issue/slug into a single node identifier."""
    volume = (volume or "").strip()
    issue = (issue or "").strip()
    slug = (slug or "").strip()
    return "-".join(part for part in (volume, issue, slug) if part)


def build_edgelist(input_path, output_path):
    rows_written = 0
    skipped = 0

    with open(input_path, "r", newline="", encoding="utf-8") as infile:
        reader = csv.DictReader(infile)
        missing = {"volume", "issue", "slug", "citation"} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Input CSV is missing expected column(s): {missing}")

        with open(output_path, "w", newline="", encoding="utf-8") as outfile:
            writer = csv.writer(outfile)
            writer.writerow(["Node_1", "Node_2"])

            for row in reader:
                citation = (row.get("citation") or "").strip()
                if not citation:
                    skipped += 1
                    continue

                node_1 = build_node_1(row.get("volume"), row.get("issue"), row.get("slug"))
                if not node_1:
                    skipped += 1
                    continue

                writer.writerow([node_1, citation])
                rows_written += 1

    print(f"Wrote {rows_written} edges to {output_path}")
    if skipped:
        print(f"Skipped {skipped} rows (missing citation or volume/issue/slug).")


def main():
    input_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_INPUT
    output_path = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_OUTPUT

    if not input_path.exists():
        print(f"Input file not found: {input_path}")
        sys.exit(1)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    build_edgelist(input_path, output_path)


if __name__ == "__main__":
    main()
