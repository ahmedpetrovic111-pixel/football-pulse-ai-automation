#!/usr/bin/env python3
"""7.SPORT match data integrity checks.

Football-Data.org remains the primary data feed. This script validates the
received payload locally only. It does not call ESPN or any undocumented
third-party endpoint, and it never labels a match independently verified.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

INPUT = Path("fixtures.json")
OUTPUT = Path("match_verification.json")


def inspect_match(match: dict) -> dict:
    competition = match.get("competition") or {}
    home = match.get("homeTeam") or {}
    away = match.get("awayTeam") or {}
    score = (match.get("score") or {}).get("fullTime") or {}
    status = match.get("status")
    problems = []

    if not match.get("id"):
        problems.append("ID pertandingan tidak tersedia.")
    if not match.get("utcDate"):
        problems.append("Tanggal pertandingan tidak tersedia.")
    if not competition.get("name") or not competition.get("code"):
        problems.append("Identitas kompetisi tidak lengkap.")
    if not home.get("name") or not away.get("name"):
        problems.append("Identitas tim kandang/tandang tidak lengkap.")
    if home.get("id") and away.get("id") and home.get("id") == away.get("id"):
        problems.append("ID tim kandang dan tandang sama.")

    if status == "FINISHED":
        try:
            hs, aws = int(score["home"]), int(score["away"])
            if hs < 0 or aws < 0:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            problems.append("Skor akhir pertandingan tidak lengkap atau tidak valid.")

    return {
        "football_data_match_id": match.get("id"),
        "date_utc": match.get("utcDate"),
        "competition": competition.get("name"),
        "competition_code": competition.get("code"),
        "home": home.get("shortName") or home.get("name"),
        "away": away.get("shortName") or away.get("name"),
        "status_from_primary_source": status,
        "full_time_score": score if status == "FINISHED" else None,
        "integrity_status": "DATA_INTEGRITY_OK" if not problems else "DATA_INTEGRITY_ISSUE",
        "external_confirmation": "PENDING_MANUAL_CHECK" if status == "FINISHED" else "NOT_APPLICABLE",
        "issues": problems,
    }


def main() -> int:
    if not INPUT.exists():
        raise RuntimeError("fixtures.json tidak ditemukan.")
    payload = json.loads(INPUT.read_text(encoding="utf-8"))
    if payload.get("provider") != "football-data.org":
        raise RuntimeError("Sumber fixtures.json bukan football-data.org; proses dihentikan.")
    matches = payload.get("matches")
    if not isinstance(matches, list):
        raise RuntimeError("fixtures.json tidak memiliki daftar matches yang valid.")

    checked = [inspect_match(m) for m in matches if isinstance(m, dict)]
    finished = [m for m in checked if m["status_from_primary_source"] == "FINISHED"]
    issues = [m for m in checked if m["integrity_status"] == "DATA_INTEGRITY_ISSUE"]
    report = {
        "verification": "7.SPORT Match Verification",
        "primary_source": "Football-Data.org",
        "automated_secondary_source": None,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "fixtures_updated_at": payload.get("updatedAt"),
        "checked_matches": len(checked),
        "finished_matches": len(finished),
        "counts": {
            "DATA_INTEGRITY_OK": sum(m["integrity_status"] == "DATA_INTEGRITY_OK" for m in checked),
            "DATA_INTEGRITY_ISSUE": len(issues),
            "PENDING_MANUAL_CHECK": sum(m["external_confirmation"] == "PENDING_MANUAL_CHECK" for m in checked),
        },
        "matches": checked,
        "policy": (
            "Local structural validation only. No ESPN endpoint or automated third-party access is used. "
            "DATA_INTEGRITY_OK does not mean independently fact-verified. Finished-match facts require "
            "manual confirmation against a suitable official or authorized source before editorial use."
        ),
    }
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"Match data integrity: {report['counts']['DATA_INTEGRITY_OK']} valid, "
        f"{report['counts']['DATA_INTEGRITY_ISSUE']} issues; "
        f"{report['counts']['PENDING_MANUAL_CHECK']} finished matches await independent confirmation."
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print("ERROR:", str(exc), file=sys.stderr)
        raise SystemExit(1)
