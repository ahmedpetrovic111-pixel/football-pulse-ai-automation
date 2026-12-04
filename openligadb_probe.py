#!/usr/bin/env python3
"""One-off OpenLigaDB facts-only comparison probe for 7.SPORT.

Football-Data.org remains the primary feed. OpenLigaDB is queried only for
minimal match facts. Raw responses, logos, images, articles, and all other
third-party content are discarded immediately. Only statuses keyed by the
primary match IDs are written to the report.
"""
from __future__ import annotations

import json
import os
import re
import time
import unicodedata
import urllib.request
from collections import Counter
from pathlib import Path

BASE = "https://api.openligadb.de"
INPUT = Path("fixtures.json")
OUTPUT = Path("openligadb_probe_report.json")
USER_AGENT = "7SPORT-Match-Facts-Check/1.0 (+https://petrovic111-football-pulse-ai.static.hf.space/)"
# Only the 2026/27 Premier League was found in the provider's current league
# directory for the sampled season. Do not infer coverage for other leagues.
LEAGUES = {
    "PL": ("pl", 2026),
    "BL1": ("bl1", 2026),  # Bundesliga 2026/27
}


def norm(value: object) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.lower().replace("&", "and")
    value = re.sub(r"\b(fc|cf|afc|sc|club)\b", " ", value)
    return re.sub(r"[^a-z0-9]+", "", value)


ALIASES = {
    "nottingham": "nottinghamforest",
    "mancity": "manchestercity",
    "manunited": "manchesterunited",
    "brightonhove": "brightonandhovealbion",
    "newcastle": "newcastleunited",
}


def team_key(value: object) -> str:
    key = norm(value)
    return ALIASES.get(key, key)


def api_get(path: str) -> list | dict:
    request = urllib.request.Request(
        f"{BASE}/{path.lstrip('/')}",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=25) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP_{response.status}")
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, (list, dict)):
        raise RuntimeError("INVALID_JSON_SHAPE")
    return payload


def get_final_score(match: dict) -> tuple[int, int] | None:
    results = match.get("matchResults") or []
    # OpenLigaDB stores half-time and full-time results as separate records.
    final = [r for r in results if norm(r.get("resultName")) in {"endergebnis", "finalresult"}]
    if not final:
        # Do not guess which score is full time if result labels are absent.
        return None
    selected = final[-1]
    try:
        return int(selected["pointsTeam1"]), int(selected["pointsTeam2"])
    except (KeyError, TypeError, ValueError):
        return None


def main() -> int:
    primary = json.loads(INPUT.read_text(encoding="utf-8"))
    if primary.get("provider") != "football-data.org":
        raise RuntimeError("Primary feed guard failed; expected Football-Data.org.")

    finished = [m for m in primary.get("matches", []) if m.get("status") == "FINISHED"]
    checked: list[dict] = []
    by_comp: dict[str, list[dict]] = {}
    for match in finished:
        code = (match.get("competition") or {}).get("code")
        by_comp.setdefault(code, []).append(match)

    for code, matches in by_comp.items():
        league = LEAGUES.get(code)
        if not league:
            checked.extend({
                "football_data_match_id": m.get("id"),
                "status": "UNCONFIRMED",
                "reason": "LEAGUE_NOT_IN_CURRENT_OPENLIGADB_COVERAGE",
            } for m in matches)
            continue

        shortcut, season = league
        try:
            # One season-level request per supported league, not one request per match.
            events = api_get(f"getmatchdata/{shortcut}/{season}")
            if not isinstance(events, list):
                raise RuntimeError("INVALID_MATCH_LIST")
        except Exception as exc:
            reason = "RATE_LIMIT_OR_HTTP_ERROR" if "429" in str(exc) else "API_UNAVAILABLE"
            checked.extend({
                "football_data_match_id": m.get("id"),
                "status": "UNCONFIRMED",
                "reason": reason,
            } for m in matches)
            continue

        for match in matches:
            date = (match.get("utcDate") or "")[:10]
            home_obj, away_obj = match.get("homeTeam") or {}, match.get("awayTeam") or {}
            home = team_key(home_obj.get("shortName") or home_obj.get("name"))
            away = team_key(away_obj.get("shortName") or away_obj.get("name"))
            candidates = [
                event for event in events
                if (event.get("matchDateTimeUTC") or event.get("matchDateTime") or "")[:10] == date
                and team_key((event.get("team1") or {}).get("teamName")) == home
                and team_key((event.get("team2") or {}).get("teamName")) == away
            ]
            if not candidates:
                checked.append({
                    "football_data_match_id": match.get("id"),
                    "status": "UNCONFIRMED",
                    "reason": "NO_MATCHING_EVENT_IN_OPENLIGADB",
                })
                continue
            other_score = get_final_score(candidates[0])
            primary_score = (match.get("score") or {}).get("fullTime") or {}
            try:
                expected = int(primary_score["home"]), int(primary_score["away"])
            except (KeyError, TypeError, ValueError):
                other_score = None
                expected = None
            if other_score is None or expected is None:
                checked.append({
                    "football_data_match_id": match.get("id"),
                    "status": "UNCONFIRMED",
                    "reason": "FINAL_SCORE_UNAVAILABLE",
                })
            else:
                checked.append({
                    "football_data_match_id": match.get("id"),
                    "status": "MATCH" if expected == other_score else "MISMATCH",
                })
        time.sleep(1)

    counts = Counter(item["status"] for item in checked)
    reason_counts = Counter(item.get("reason", "NONE") for item in checked)
    report = {
        "verification": "7.SPORT OpenLigaDB facts-only probe",
        "primary_source": "Football-Data.org",
        "comparison_source": "OpenLigaDB official API",
        "raw_api_payloads_saved": False,
        "non_fact_content_collected": False,
        "checked_matches": len(checked),
        "counts": {key: counts.get(key, 0) for key in ("MATCH", "MISMATCH", "UNCONFIRMED")},
        "reason_counts": dict(sorted(reason_counts.items())),
        "records": checked,
        "note": "Internal comparison only. Football-Data.org remains primary. No third-party content or media is copied or published.",
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = (
        f"OpenLigaDB probe: {len(checked)} matches checked; "
        f"{counts.get('MATCH', 0)} MATCH, {counts.get('MISMATCH', 0)} MISMATCH, "
        f"{counts.get('UNCONFIRMED', 0)} UNCONFIRMED."
    )
    print(summary)
    print("Per-match statuses: " + "; ".join(
        f"{item['football_data_match_id']}={item['status']}" + (f"({item['reason']})" if item.get("reason") else "")
        for item in checked
    ))
    print("Reason codes: " + ", ".join(f"{key}={value}" for key, value in sorted(reason_counts.items())))
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
            stream.write("## 7.SPORT — OpenLigaDB facts-only probe\n\n")
            stream.write(summary + "\n")
            stream.write("Reason codes: " + ", ".join(f"{key}={value}" for key, value in sorted(reason_counts.items())) + "\n\n")
            stream.write("Only comparison statuses keyed by Football-Data.org match ID were retained. Raw API responses and non-fact content were not saved.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
