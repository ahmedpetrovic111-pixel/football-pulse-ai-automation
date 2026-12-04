#!/usr/bin/env python3
"""Facts-only Openfootball comparison probe for 7.SPORT.

Controlled test trigger: 2026-12-05.

Football-Data.org remains the primary feed. Openfootball's CC0 match dataset is
used only to compare date, home team, away team, and full-time score. Raw
third-party payloads and all non-fact content are discarded; only comparison
statuses keyed by Football-Data.org match IDs are written.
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

BASE = "https://raw.githubusercontent.com/openfootball/football.json/master"
INPUT = Path("fixtures.json")
OUTPUT = Path("openfootball_probe_report.json")
USER_AGENT = "7SPORT-Match-Facts-Check/1.0 (+https://petrovic111-football-pulse-ai.static.hf.space/)"
# Openfootball football.json season file codes for 2026/27.
LEAGUES = {
    "PL": "en.1.json",
    "BL1": "de.1.json",
    "PD": "es.1.json",
    "SA": "it.1.json",
    "FL1": "fr.1.json",
}


def norm(value: object) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.lower().replace("&", "and")
    value = re.sub(r"\b(fc|cf|afc|sc|club|calcio)\b", " ", value)
    return re.sub(r"[^a-z0-9]+", "", value)


ALIASES = {
    "nottingham": "nottinghamforest",
    "mancity": "manchestercity",
    "manunited": "manchesterunited",
    "brighton": "brightonandhovealbion",
    "brightonhove": "brightonandhovealbion",
    "newcastle": "newcastleunited",
    "internazionalemilano": "internazionale",
    "barca": "barcelona",
    "inter": "internazionale",
    "parissaintgermain": "parissaintgermain",
    "bayernmunchen": "bayernmunich",
}


def team_key(value: object) -> str:
    key = norm(value)
    return ALIASES.get(key, key)


def fetch_json(filename: str) -> dict:
    request = urllib.request.Request(
        f"{BASE}/2026-27/{filename}",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP_{response.status}")
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("matches"), list):
        raise RuntimeError("INVALID_DATASET_SHAPE")
    return payload


def full_time_score(event: dict) -> tuple[int, int] | None:
    score = event.get("score")
    if not isinstance(score, dict):
        return None
    ft = score.get("ft")
    if not isinstance(ft, list) or len(ft) != 2:
        return None
    try:
        return int(ft[0]), int(ft[1])
    except (TypeError, ValueError):
        return None


def main() -> int:
    primary = json.loads(INPUT.read_text(encoding="utf-8"))
    if primary.get("provider") != "football-data.org":
        raise RuntimeError("Primary feed guard failed; expected Football-Data.org.")

    finished = [m for m in primary.get("matches", []) if m.get("status") == "FINISHED"]
    by_comp: dict[str, list[dict]] = {}
    for match in finished:
        code = (match.get("competition") or {}).get("code")
        by_comp.setdefault(code, []).append(match)

    checked: list[dict] = []
    for code, matches in by_comp.items():
        filename = LEAGUES.get(code)
        if not filename:
            checked.extend({
                "football_data_match_id": m.get("id"),
                "status": "UNCONFIRMED",
                "reason": "LEAGUE_NOT_CONFIGURED",
            } for m in matches)
            continue
        try:
            dataset = fetch_json(filename)
            events = dataset["matches"]
        except Exception as exc:
            reason = "RATE_LIMIT_OR_HTTP_ERROR" if "429" in str(exc) else "DATASET_UNAVAILABLE"
            checked.extend({
                "football_data_match_id": m.get("id"),
                "status": "UNCONFIRMED",
                "reason": reason,
            } for m in matches)
            continue

        for match in matches:
            date = (match.get("utcDate") or "")[:10]
            home_obj = match.get("homeTeam") or {}
            away_obj = match.get("awayTeam") or {}
            home = team_key(home_obj.get("shortName") or home_obj.get("name"))
            away = team_key(away_obj.get("shortName") or away_obj.get("name"))
            candidates = [
                event for event in events
                if event.get("date") == date
                and team_key(event.get("team1")) == home
                and team_key(event.get("team2")) == away
            ]
            if len(candidates) != 1:
                checked.append({
                    "football_data_match_id": match.get("id"),
                    "status": "UNCONFIRMED",
                    "reason": "NO_MATCH_OR_AMBIGUOUS_MATCH" if not candidates else "AMBIGUOUS_MATCH",
                })
                continue
            other_score = full_time_score(candidates[0])
            primary_score = (match.get("score") or {}).get("fullTime") or {}
            try:
                expected = int(primary_score["home"]), int(primary_score["away"])
            except (KeyError, TypeError, ValueError):
                expected = None
            if other_score is None or expected is None:
                checked.append({
                    "football_data_match_id": match.get("id"),
                    "status": "UNCONFIRMED",
                    "reason": "FULL_TIME_SCORE_UNAVAILABLE",
                })
            else:
                checked.append({
                    "football_data_match_id": match.get("id"),
                    "status": "MATCH" if expected == other_score else "MISMATCH",
                })
        time.sleep(1)

    counts = Counter(item["status"] for item in checked)
    reasons = Counter(item.get("reason", "NONE") for item in checked)
    report = {
        "verification": "7.SPORT Openfootball facts-only probe",
        "primary_source": "Football-Data.org",
        "comparison_source": "openfootball/football.json",
        "comparison_dataset_license": "CC0-1.0",
        "raw_api_payloads_saved": False,
        "non_fact_content_collected": False,
        "checked_matches": len(checked),
        "counts": {key: counts.get(key, 0) for key in ("MATCH", "MISMATCH", "UNCONFIRMED")},
        "reason_counts": dict(sorted(reasons.items())),
        "records": checked,
        "note": "Internal comparison only. Football-Data.org remains primary. Openfootball data is volunteer-maintained and may be incomplete or delayed; no third-party content or media is copied or published.",
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = (
        f"Openfootball probe: {len(checked)} matches checked; "
        f"{counts.get('MATCH', 0)} MATCH, {counts.get('MISMATCH', 0)} MISMATCH, "
        f"{counts.get('UNCONFIRMED', 0)} UNCONFIRMED."
    )
    print(summary)
    print("Per-match statuses: " + "; ".join(
        f"{item['football_data_match_id']}={item['status']}" +
        (f"({item['reason']})" if item.get("reason") else "")
        for item in checked
    ))
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
            stream.write("## 7.SPORT — Openfootball facts-only probe\n\n")
            stream.write(summary + "\n")
            stream.write("Only comparison statuses keyed by Football-Data.org match ID were retained. Raw datasets and non-fact content were not saved.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
