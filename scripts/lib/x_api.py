"""
X API v2 backend for last30days-skill.

Provides search_x() and build_query() for querying the X (Twitter) API.
Search keywords are space-joined; multi-word topics are NOT compiled as
an exact phrase so that the API returns results when the full phrase
does not appear verbatim.

Bug fix: search_x() now relaxes multi-word queries by dropping trailing
tokens (up to MAX_RELAXATION_ATTEMPTS) until the API returns items.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import requests

logger = logging.getLogger(__name__)

# X API v2 endpoint for recent search
X_API_SEARCH_URL = "https://api.x.com/2/tweets/search/recent"

# Maximum number of relaxation attempts: start with full token set,
# then drop one trailing token at a time, never below 1 token.
MAX_RELAXATION_ATTEMPTS = 3


def build_query(topic: str, *, exact_phrase: bool = False) -> str:
    """
    Build an X API v2 search query from a topic string.

    Parameters
    ----------
    topic: str
        The user-facing topic/query string.
    exact_phrase: bool, default False
        If True, wraps the entire topic in quotes (exact phrase).
        Used by callers other than search_x().

    Returns
    -------
    str
        The query string suitable for X API v2.
        When exact_phrase=False (the default for search_x), tokens are
        space-joined without quote wrapping, allowing the API to match
        any of the keywords via implicit AND.
    """
    tokens = [t for t in topic.split() if t]
    if not tokens:
        return ""
    if exact_phrase:
        return '"' + " ".join(tokens) + '"'
    return " ".join(tokens)


def _topic_tokens(topic: str) -> list[str]:
    """Split a topic into its word tokens, stripping empties."""
    return [t for t in topic.split() if t]


def _compile_keywords(tokens: list[str]) -> str:
    """Join tokens with spaces for an X API keyword query."""
    return " ".join(tokens)


def _relaxations(tokens: list[str]) -> list[list[str]]:
    """
    Yield token sets for query relaxation.

    Starts with the full token set, then progressively drops the last
    token, never dropping below one token. Capped at
    MAX_RELAXATION_ATTEMPTS iterations.

    Example: tokens = ["a", "b", "c", "d"]\n\n    Two-token case: tokens = ["a", "b"] yields ["a", "b"], ["a"], ["a"]
    yields: ["a", "b", "c", "d"], ["a", "b", "c"], ["a", "b"]
    """
    n = len(tokens)
    for attempt in range(MAX_RELAXATION_ATTEMPTS):
        # Drop the last `attempt` tokens, but keep at least 1
        keep = n - attempt
        if keep < 1:
            keep = 1
        yield tokens[:keep]


def search_x(
    topic: str,
    bearer_token: str,
    *,
    quick: bool = False,
    emit: str | None = None,
) -> dict[str, Any]:
    """
    Search X (Twitter) for recent tweets matching *topic*.

    The query is built from the topic tokens and then relaxed by dropping
    trailing tokens if the initial query returns no results. This avoids
    the common failure mode where a multi-word exact phrase never appears
    verbatim in tweets, resulting in 0 results despite healthy API health.

    Parameters
    ----------
    topic: str
        The search topic/keywords.
    bearer_token: str
        Authenticated X API bearer token.
    quick: bool, default False
        If True, limits the search to a minimal query for speed.
    emit: str | None, default None
        Emission target for status logs (e.g. "json", "stderr").

    Returns
    -------
    dict
        Parsed JSON response from the X API, or a local dict with
        `results` and `query_info` keys if the API request fails.
    """
    tokens = _topic_tokens(topic)
    if not tokens:
        if emit:
            logger.info("[xapi] no tokens in topic")
        return {"results": [], "query_info": {"topic": topic, "query": ""}}

    # Build the initial keyword query (space-joined, no exact phrase)
    query = _compile_keywords(tokens)
    attempt = 0

    while True:
        params = {
            "query": query,
            "max_results": 10 if quick else 50,
            "tweet.fields": "created_at,author_id,public_metrics",
        }
        headers = {
            "Authorization": f"Bearer {bearer_token}",
            "User-Agent": "last30days-skill/1.0",
        }

        if emit:
            logger.info(f"[xapi] attempt {attempt + 1}: query={query}")

        try:
            resp = requests.get(X_API_SEARCH_URL, params=params, headers=headers, timeout=30)
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:  # noqa: BLE001
            if emit:
                logger.info(f"[xapi] error: {exc}")
            return {"results": [], "query_info": {"topic": topic, "query": query, "error": str(exc)}}

        results = data.get("data", [])
        if results:
            if emit:
                logger.info(f"[xapi] success after {attempt + 1} attempt(s): {len(results)} results for query={query}")
            return {"results": results, "query_info": {"topic": topic, "query": query}}

        # No results – relax the query by dropping one trailing token
        attempt += 1
        relaxed = list(_relaxations(tokens))
        if attempt >= len(relaxed):
            # Exhausted all relaxations without results
            if emit:
                logger.info(f"[xapi] no posts after {MAX_RELAXATION_ATTEMPTS} relaxations; loosening the keyword AND")
            return {"results": [], "query_info": {"topic": topic, "query": query, "relaxed": False}}

        # Use the next relaxed token set
        query = _compile_keywords(relaxed[attempt])


def build_keyword_query(topic: str) -> str:
    """
    Deprecated alias for build_query(topic, exact_phrase=False).

    Kept for backward compatibility; search_x() now uses
    _topic_tokens() + _compile_keywords() + _relaxations() internally.
    """
    return build_query(topic, exact_phrase=False)
