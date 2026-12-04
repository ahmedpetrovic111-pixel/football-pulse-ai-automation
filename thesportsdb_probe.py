#!/usr/bin/env python3
"""One-off, facts-only TheSportsDB comparison probe for 7.SPORT.

Football-Data.org remains the sole primary feed. This probe reads only the
official TheSportsDB API endpoints, keeps only match facts in memory, and
prints/stores only comparison statuses keyed by Football-Data.org match ID.
No articles, images, logos, metadata, branding, or raw API responses are saved.
"""
from __future__ import annotations

import json
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

BASE = "https://www.thesportsdb.com/api/v1/json/123"
INPUT = Path("fixtures.json")
OUTPUT = Path("thesportsdb_probe_report.json")
LEAGUES = {
    "PL": {"country": "England", "league_id": "4328", "names": {"english premier league", "premier league"}},
    "PD": {"country": "Spain", "names": {"spanish la liga", "la liga"}},
}
USER_AGENT = "7SPORT-Match-Facts-Check/1.0"


def norm(value: object) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.lower().replace("&", "and")
    value = re.sub(r"\b(fc|cf|afc|sc|club)\b", " ", value)
    return re.sub(r"[^a-z0-9]+", "", value)


ALIASES = {
    "barca": "barcelona",
    "atleti": "atleticomadrid",
    "nottingham": "nottinghamforest",
    "brightonhove": "brightonandhovealbion",
    "mancity": "manchestercity",
    "manunited": "manchesterunited",
}


def team_key(value: object) -> str:
    key = norm(value)
    return ALIASES.get(key, key)


def api_get(path: str, params: dict[str, str]) -> dict:
    query = urllib.parse.urlencode(params)
    request = urllib.request.Request(
        f"{BASE}/{path}?{query}",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP_{response.status}")
        data = json.loads(response.read().decode("utf-8"))
    if not isinstance(data, dict):
        raise RuntimeError("INVALID_JSON_SHAPE")
    return data


def league_id_for(code: str) -> str | None:
    config = LEAGUES[code]
    # The official API documentation itself uses 4328 as the English Premier League ID.
    if config.get("league_id"):
        return config["league_id"]
    data = api_get("search_all_leagues.php", {"c": config["country"], "s": "Soccer"})
    for league in data.get("countries") or []:
        if norm(league.get("strLeague")) in {norm(n) for n in config["names"]}:
            return str(league.get("idLeague") or "")
    return None


def compare_competition(matches: list[dict], code: str) -> list[dict]:
    try:
        league_id = league_id_for(code)
        if not league_id:
            return [{"football_data_match_id": m.get("id"), "status": "UNCONFIRMED", "reason": "LEAGUE_NOT_FOUND_IN_FREE_LIST"} for m in matches]
        data = api_get("eventspastleague.php", {"id": league_id})
        # TheSportsDB v1 schedule endpoints return the event collection as "events".
        # Accept "results" as a compatibility fallback, but never retain raw objects.
        events = data.get("events") or data.get("results") or []
        results = []
        for match in matches:
            date = (match.get("utcDate") or "")[:10]
            home = team_key((match.get("homeTeam") or {}).get("shortName") or (match.get("homeTeam") or {}).get("name"))
            away = team_key((match.get("awayTeam") or {}).get("shortName") or (match.get("awayTeam") or {}).get("name"))
            candidates = [
                event for event in events
                if (event.get("dateEvent") or "") == date
                and team_key(event.get("strHomeTeam")) == home
                and team_key(event.get("strAwayTeam")) == away
            ]
            if not candidates:
                results.append({"football_data_match_id": match.get("id"), "status": "UNCONFIRMED", "reason": "NO_MATCHING_EVENT_IN_FREE_FEED"})
                continue
            event = candidates[0]
            try:
                primary = (int((match.get("score") or {}).get("fullTime", {}).get("home")),
                           int((match.get("score") or {}).get("fullTime", {}).get("away")))
                secondary = (int(event.get("intHomeScore")), int(event.get("intAwayScore")))
            except (TypeError, ValueError):
                status = "UNCONFIRMED"
                reason = "SCORE_UNAVAILABLE"
            else:
                status = "MATCH" if primary == secondary else "MISMATCH"
                reason = None
            record = {"football_data_match_id": match.get("id"), "status": status}
            if reason:
                record["reason"] = reason
            results.append(record)
        return results
    except Exception as exc:
        # Do not log response bodies or any third-party content.
        reason = "RATE_LIMIT_OR_HTTP_ERROR" if "429" in str(exc) else "API_OR_COVERAGE_UNAVAILABLE"
        return [{"football_data_match_id": m.get("id"), "status": "UNCONFIRMED", "reason": reason} for m in matches]


def main() -> int:
    payload = json.loads(INPUT.read_text(encoding="utf-8"))
    if payload.get("provider") != "football-data.org":
        raise RuntimeError("Primary feed guard failed; expected Football-Data.org.")
    finished = [m for m in payload.get("matches", []) if m.get("status") == "FINISHED"]
    by_comp: dict[str, list[dict]] = {}
    for match in finished:
        code = (match.get("competition") or {}).get("code")
        if code in LEAGUES:
            by_comp.setdefault(code, []).append(match)

    checked = []
    for code, matches in by_comp.items():
        checked.extend(compare_competition(matches, code))
        time.sleep(1)  # Stay comfortably below the published free rate limit.

    counts = Counter(item["status"] for item in checked)
    report = {
        "verification": "7.SPORT TheSportsDB facts-only probe",
        "primary_source": "Football-Data.org",
        "comparison_source": "TheSportsDB official API",
        "raw_api_payloads_saved": False,
        "non_fact_content_collected": False,
        "checked_matches": len(checked),
        "counts": {key: counts.get(key, 0) for key in ("MATCH", "MISMATCH", "UNCONFIRMED")},
        "records": checked,
        "note": "Internal comparison only. Football-Data.org remains primary. No third-party content or media is copied or published.",
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = (
        f"TheSportsDB probe: {len(checked)} matches checked; "
        f"{counts.get('MATCH', 0)} MATCH, {counts.get('MISMATCH', 0)} MISMATCH, "
        f"{counts.get('UNCONFIRMED', 0)} UNCONFIRMED."
    )
    print(summary)
    reason_counts = Counter(item.get("reason", "NONE") for item in checked)
    print("Reason codes: " + ", ".join(f"{key}={value}" for key, value in sorted(reason_counts.items())))
    if "GITHUB_STEP_SUMMARY" in __import__("os").environ:
        with open(__import__("os").environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
            stream.write("## 7.SPORT — TheSportsDB facts-only probe\n\n")
            stream.write(summary + "\n\n")
            reason_counts = Counter(item.get("reason", "NONE") for item in checked)
            stream.write("Reason codes: " + ", ".join(f"{key}={value}" for key, value in sorted(reason_counts.items())) + "\n\n")
            stream.write("Only comparison statuses keyed by Football-Data.org match ID were retained. Raw API responses and non-fact content were not saved.\n")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
