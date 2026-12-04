#!/usr/bin/env python3
"""Independent match-fact verification: Football-Data.org primary, ESPN scoreboard secondary.

This job never changes fixtures.json and never publishes editorial content.
Only completed matches are compared. Unmatched or unavailable ESPN records are
held for manual review rather than being treated as verified.
"""
from __future__ import annotations

import json
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

INPUT = Path("fixtures.json")
OUTPUT = Path("match_verification.json")
ESPN_ROOT = "https://site.api.espn.com/apis/site/v2/sports/soccer"
ESPN_LEAGUES = {
    "PL": "eng.1",
    "PD": "esp.1",
    "SA": "ita.1",
    "BL1": "ger.1",
    "FL1": "fra.1",
    "CL": "uefa.champions",
}
TEAM_ALIASES = {
    "manchester united": {"manchester united", "man united"},
    "manchester city": {"manchester city", "man city"},
    "tottenham hotspur": {"tottenham hotspur", "tottenham"},
    "brighton hove albion": {"brighton hove albion", "brighton and hove albion", "brighton hove", "brighton and hove", "brighton"},
    "newcastle united": {"newcastle united", "newcastle"},
    "west ham united": {"west ham united", "west ham"},
    "wolverhampton wanderers": {"wolverhampton wanderers", "wolves"},
    "nottingham forest": {"nottingham forest", "nottingham"},
    "leicester city": {"leicester city", "leicester"},
    "crystal palace": {"crystal palace"},
    "athletic club": {"athletic club", "athletic bilbao"},
    "barcelona": {"barcelona", "barca"},
    "atletico madrid": {"atletico madrid", "atleti"},
    "paris saint germain": {"paris saint germain", "paris saint-germain", "psg"},
    "internazionale": {"internazionale", "inter", "inter milan"},
    "ac milan": {"ac milan", "milan"},
    "bayern munich": {"bayern munich", "bayern munchen", "fc bayern munchen"},
    "borussia dortmund": {"borussia dortmund", "dortmund"},
}


def normalize_team(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.casefold().replace("&", " and ")
    value = re.sub(r"[^a-z0-9 ]+", " ", value)
    value = re.sub(r"\b(fc|cf|afc|sc|ac|club|football club)\b", " ", value)
    return " ".join(value.split())


def team_matches(primary: str, secondary: str) -> bool:
    a, b = normalize_team(primary), normalize_team(secondary)
    if a == b:
        return True
    for canonical, aliases in TEAM_ALIASES.items():
        normalized = {normalize_team(x) for x in aliases | {canonical}}
        if a in normalized and b in normalized:
            return True
    return False


def api_get(url: str) -> dict:
    request = Request(url, headers={
        "User-Agent": "7SPORT-Match-Verification/1.0",
        "Accept": "application/json",
    })
    with urlopen(request, timeout=25) as response:
        return json.loads(response.read().decode("utf-8"))


def score_value(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def event_competitors(event: dict):
    competitions = event.get("competitions") or []
    if not competitions:
        return None, None
    competitors = competitions[0].get("competitors") or []
    home = next((x for x in competitors if x.get("homeAway") == "home"), None)
    away = next((x for x in competitors if x.get("homeAway") == "away"), None)
    return home, away


def load_espn_events(matches: list[dict]) -> tuple[dict, dict]:
    requests = {}
    errors = {}
    for match in matches:
        if match.get("status") != "FINISHED":
            continue
        code = (match.get("competition") or {}).get("code")
        league = ESPN_LEAGUES.get(code)
        date = str(match.get("utcDate", ""))[:10]
        if league and re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            requests[(league, date)] = None

    for index, (league, date) in enumerate(sorted(requests)):
        if index:
            time.sleep(0.35)
        url = f"{ESPN_ROOT}/{league}/scoreboard?" + urlencode({"dates": date.replace("-", "")})
        try:
            payload = api_get(url)
            events = payload.get("events")
            if not isinstance(events, list):
                raise ValueError("ESPN response tidak memiliki daftar events.")
            requests[(league, date)] = events
        except (HTTPError, URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            errors[f"{league}:{date}"] = str(exc)[:300]
            requests[(league, date)] = []
    return requests, errors


def verify_one(match: dict, event_list: list[dict] | None) -> dict:
    home = (match.get("homeTeam") or {}).get("shortName") or (match.get("homeTeam") or {}).get("name") or ""
    away = (match.get("awayTeam") or {}).get("shortName") or (match.get("awayTeam") or {}).get("name") or ""
    comp = (match.get("competition") or {}).get("code", "")
    date = str(match.get("utcDate", ""))[:10]
    score = (match.get("score") or {}).get("fullTime") or {}
    primary_score = (score_value(score.get("home")), score_value(score.get("away")))
    base = {
        "football_data_match_id": match.get("id"),
        "date_utc": date,
        "competition": (match.get("competition") or {}).get("name"),
        "competition_code": comp,
        "home": home,
        "away": away,
        "football_data_score": list(primary_score),
        "secondary_source": "ESPN public scoreboard",
        "secondary_source_url": (
            f"{ESPN_ROOT}/{ESPN_LEAGUES.get(comp, 'unknown')}/scoreboard?dates={date.replace('-', '')}"
        ),
    }
    if event_list is None:
        return {**base, "status": "REVIEW_REQUIRED", "reason": "Kompetisi/tanggal belum dapat diperiksa."}
    candidate = None
    for event in event_list:
        espn_home, espn_away = event_competitors(event)
        if not espn_home or not espn_away:
            continue
        hname = (espn_home.get("team") or {}).get("displayName") or espn_home.get("displayName") or ""
        aname = (espn_away.get("team") or {}).get("displayName") or espn_away.get("displayName") or ""
        if team_matches(home, hname) and team_matches(away, aname):
            candidate = (event, espn_home, espn_away)
            break
    if not candidate:
        return {**base, "status": "REVIEW_REQUIRED", "reason": "Pertandingan tidak ditemukan dengan pasangan tim yang cocok di ESPN."}

    event, espn_home, espn_away = candidate
    hscore = score_value(espn_home.get("score"))
    ascore = score_value(espn_away.get("score"))
    state = ((event.get("status") or {}).get("type") or {}).get("state")
    espn_status = ((event.get("status") or {}).get("type") or {}).get("name")
    result = {
        **base,
        "espn_event_id": event.get("id"),
        "espn_date": str(event.get("date", ""))[:10],
        "espn_home": (espn_home.get("team") or {}).get("displayName") or espn_home.get("displayName"),
        "espn_away": (espn_away.get("team") or {}).get("displayName") or espn_away.get("displayName"),
        "espn_score": [hscore, ascore],
        "espn_status": espn_status,
    }
    if primary_score[0] is None or primary_score[1] is None or hscore is None or ascore is None:
        return {**result, "status": "REVIEW_REQUIRED", "reason": "Skor akhir tidak lengkap pada salah satu sumber."}
    if primary_score != (hscore, ascore):
        return {**result, "status": "DATA_MISMATCH", "reason": "Skor Football-Data.org dan ESPN berbeda."}
    if state != "post":
        return {**result, "status": "REVIEW_REQUIRED", "reason": "ESPN belum menandai pertandingan sebagai selesai."}
    return {**result, "status": "VERIFIED", "reason": "Tim kandang/tandang, skor akhir, dan status selesai cocok pada kedua sumber."}


def main() -> int:
    if not INPUT.exists():
        raise RuntimeError("fixtures.json tidak ditemukan.")
    payload = json.loads(INPUT.read_text(encoding="utf-8"))
    if payload.get("provider") != "football-data.org":
        raise RuntimeError("Sumber fixtures.json bukan football-data.org; proses dihentikan.")
    matches = payload.get("matches")
    if not isinstance(matches, list):
        raise RuntimeError("fixtures.json tidak memiliki daftar matches yang valid.")

    finished = [m for m in matches if m.get("status") == "FINISHED"]
    events, errors = load_espn_events(finished)
    results = []
    for match in finished:
        code = (match.get("competition") or {}).get("code")
        date = str(match.get("utcDate", ""))[:10]
        league = ESPN_LEAGUES.get(code)
        event_list = events.get((league, date)) if league else None
        results.append(verify_one(match, event_list))

    counts = {key: sum(x["status"] == key for x in results)
              for key in ("VERIFIED", "REVIEW_REQUIRED", "DATA_MISMATCH")}
    report = {
        "verification": "7.SPORT Match Verification",
        "primary_source": "Football-Data.org",
        "secondary_source": "ESPN public scoreboard",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "fixtures_updated_at": payload.get("updatedAt"),
        "checked_finished_matches": len(results),
        "counts": counts,
        "source_errors": errors,
        "matches": results,
        "policy": "Verification report only. Does not alter fixtures.json, publish articles, or approve editorial content.",
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Match Verification selesai: {counts['VERIFIED']} verified, "
          f"{counts['REVIEW_REQUIRED']} perlu pemeriksaan, {counts['DATA_MISMATCH']} tidak cocok.")
    if errors:
        print(f"ESPN request errors: {len(errors)}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print("ERROR:", str(exc), file=sys.stderr)
        raise SystemExit(1)
