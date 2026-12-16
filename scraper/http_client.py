"""
scraper/http_client.py
This code was vibe coded with Claude 5.0. 

Shared HTTP helper for all Game Studies scrapers (archive/index scrapers,
modern-format scraper, legacy table scraper, citation scraper). It is currently
not referenced by the other scraper files as they are still in testing,
and being run as blocks in a colab notebook. 

Centralizes:
- a consistent, identifying User-Agent (good scraping etiquette for an
  academic project hitting someone else's site repeatedly)
- the fixed delay between requests
- basic retry-on-transient-error handling
- a helper to detect "end of volume" 404s without raising
- a single place to get a BeautifulSoup object back

Every scraper should import get_soup() / get() from here instead of
calling requests.get() directly, so the delay/User-Agent/retry behavior
stays consistent project-wide and only needs to change in one place.
"""

import time
import requests
from bs4 import BeautifulSoup

# ---- Shared config -------------------------------------------------

USER_AGENT = (
    "GameStudiesBibliometricsBot/1.0 "
    "(Academic research project; contact: TZFRAZIE@uncg.edu)"
)

HEADERS = {"User-Agent": USER_AGENT}

REQUEST_DELAY_SECONDS = 3.0   # politeness delay, applied after every request
REQUEST_TIMEOUT = 15          # seconds before giving up on a hung request
MAX_RETRIES = 3               # retries for transient errors (not 404s)
RETRY_BACKOFF_SECONDS = 5.0   # wait before retrying a transient failure


# ---- Core request helpers -------------------------------------------

def get(url, delay=REQUEST_DELAY_SECONDS):
    """
    Fetch a URL with the shared User-Agent, timeout, and retry logic.
    Always sleeps `delay` seconds after the request (success, 404, or
    failure) to keep request pacing constant regardless of outcome.

    Returns the requests.Response object, or None if all retries failed.
    A 404 is returned as a normal Response (not None) — callers decide
    what a 404 means for them (e.g. "no more issues in this volume").
    """
    attempt = 0
    response = None

    while attempt < MAX_RETRIES:
        try:
            response = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
            break
        except requests.RequestException as exc:
            attempt += 1
            print(f"  [warn] request failed ({exc}) — attempt {attempt}/{MAX_RETRIES}: {url}")
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_BACKOFF_SECONDS)

    time.sleep(delay)  # politeness delay, applies even on failure/404
    return response


def get_soup(url, delay=REQUEST_DELAY_SECONDS, parser="html.parser"):
    """
    Fetch a URL and return a BeautifulSoup object, or None if the
    request failed outright or returned a non-200 status.
    """
    response = get(url, delay=delay)

    if response is None:
        print(f"  [error] no response after retries: {url}")
        return None

    if response.status_code == 404:
        return None

    if response.status_code != 200:
        print(f"  [warn] unexpected status {response.status_code}: {url}")
        return None

    return BeautifulSoup(response.text, parser)


def is_404(url, delay=REQUEST_DELAY_SECONDS):
    """
    Convenience check used by the modern scraper to detect the end of
    a volume (an issue URL that doesn't exist returns 404).
    """
    response = get(url, delay=delay)
    return response is not None and response.status_code == 404
