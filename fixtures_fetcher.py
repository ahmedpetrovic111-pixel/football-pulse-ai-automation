#!/usr/bin/env python3
"""Fetch football-data.org fixtures and league tables for 7.SPORT.

The API token is read only from the FOOTBALL_DATA_TOKEN environment variable.
The output is a public, token-free JSON snapshot consumed by the frontend.
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API_ROOT = "https://api.football-data.org/v4"
OUTPUT = Path("fixtures.json")

COMPETITIONS = {
    "PL": {"name": "Premier League", "id": 2021},
    "PD": {"name": "La Liga", "id": 2014},
    "SA": {"name": "Serie A", "id": 2019},
    "BL1": {"name": "Bundesliga", "id": 2002},
    "FL1": {"name": "Ligue 1", "id": 2015},
    "CL": {"name": "Champions League", "id": 2001},
}
LEAGUE_TABLES = ("PL", "PD", "SA", "BL1", "FL1")


def api_get(path: str, params: dict[str, str] | None = None, extra_headers: dict[str, str] | None = None) -> dict:
    token = os.environ.get("FOOTBALL_DATA_TOKEN", "").strip()
    if not token:
        raise RuntimeError("FOOTBALL_DATA_TOKEN secret is missing.")
    url = f"{API_ROOT}{path}"
    if params:
        url += "?" + urlencode(params)
    request = Request(
        url,
        headers={
            "X-Auth-Token": token,
            "User-Agent": "7SPORT-fixtures-updater/1.0",
            "Accept": "application/json",
            **(extra_headers or {}),
        },
    )
    try:
        with urlopen(request, timeout=30) as response:
            payload = response.read().decode("utf-8")
            return json.loads(payload)
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"football-data.org returned HTTP {exc.code}: {detail}") from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"Could not reach football-data.org: {exc}") from exc


def main() -> int:
    now = datetime.now(timezone.utc)
    date_from = (now - timedelta(days=3)).date().isoformat()
    date_to = (now + timedelta(days=3)).date().isoformat()
    competition_ids = ",".join(str(item["id"]) for item in COMPETITIONS.values())

    # One request returns matches from all six subscribed competitions.
    match_payload = api_get(
        "/matches",
        {
            "competitions": competition_ids,
            "dateFrom": date_from,
            "dateTo": date_to,
            "limit": "500",
        },
        extra_headers={"X-Unfold-Goals": "true"},
    )
    matches = match_payload.get("matches")
    if not isinstance(matches, list):
        raise RuntimeError("The matches response did not contain a valid matches list.")

    standings: dict[str, dict] = {}
    errors: dict[str, str] = {}
    for index, code in enumerate(LEAGUE_TABLES):
        if index:
            time.sleep(2.2)  # Stay comfortably below the free tier's 10 calls/minute.
        try:
            data = api_get(f"/competitions/{code}/standings")
            total = next(
                (item.get("table", []) for item in data.get("standings", [])
                 if item.get("type") == "TOTAL"),
                [],
            )
            if not isinstance(total, list) or not total:
                raise RuntimeError("No TOTAL league table was returned.")
            standings[code] = {
                "competition": data.get("competition", {}),
                "season": data.get("season", {}),
                "table": total,
            }
        except Exception as exc:  # Keep other competitions usable if one table fails.
            errors[code] = str(exc)

    # Matches are the essential payload. Never replace a good snapshot with an empty one.
    if not matches and OUTPUT.exists():
        previous = json.loads(OUTPUT.read_text(encoding="utf-8"))
        previous_matches = previous.get("matches", [])
        if previous_matches:
            raise RuntimeError("API returned zero matches; kept the previous fixtures.json unchanged.")

    payload = {
        "provider": "football-data.org",
        "attribution": "Football data provided by the Football-Data.org API",
        "updatedAt": now.isoformat(),
        "dateFrom": date_from,
        "dateTo": date_to,
        "competitions": COMPETITIONS,
        "matches": matches,
        "standings": standings,
        "standingsErrors": errors,
    }
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"Saved {len(matches)} matches; {len(standings)}/{len(LEAGUE_TABLES)} league tables; "
        f"window {date_from} to {date_to}."
    )
    if errors:
        print("Standings with errors: " + ", ".join(errors))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
