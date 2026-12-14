#!/usr/bin/env python3
"""Publish 7.SPORT match-result cards only after Football-Data.org/OpenLigaDB agree.

OpenLigaDB is a facts-only comparator. Its raw payload is never stored or sent to
Groq. Groq receives only the verified fixture date, competition, teams and score.
No third-party article text, images, logos, scorers or match narrative are used.
"""
from __future__ import annotations

import json
import os
import html
import urllib.parse
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

FIXTURES = Path("fixtures.json")
OUTPUT = Path("community_articles.json")
OPENLIGA_BASE = "https://api.openligadb.de"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
USER_AGENT = "7SPORT-Verified-Match-News/1.1 (+https://petrovic111-football-pulse-ai.static.hf.space/)"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
ALLOWED_IMAGE_LICENSES = {"CC BY 4.0", "CC0 1.0", "Public domain", "Public domain mark"}
LEAGUES = {"PL": "pl", "BL1": "bl1"}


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


def season_for(iso_date: str) -> int:
    parsed = datetime.fromisoformat(iso_date.replace("Z", "+00:00"))
    return parsed.year if parsed.month >= 7 else parsed.year - 1


def api_json(url: str, timeout: int = 30) -> object:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP_{response.status}")
        return json.loads(response.read().decode("utf-8"))


def final_score(event: dict) -> tuple[int, int] | None:
    results = event.get("matchResults") or []
    finals = [
        item for item in results
        if norm(item.get("resultName")) in {"endergebnis", "finalresult"}
    ]
    if not finals:
        return None
    selected = finals[-1]
    try:
        return int(selected["pointsTeam1"]), int(selected["pointsTeam2"])
    except (KeyError, TypeError, ValueError):
        return None


def verify_match(match: dict, events: list | None) -> tuple[str, str]:
    """Return MATCH/MISMATCH/UNCONFIRMED and a reason; never guess."""
    if events is None:
        return "UNCONFIRMED", "OPENLIGADB_UNAVAILABLE"
    date = str(match.get("utcDate") or "")[:10]
    home_obj, away_obj = match.get("homeTeam") or {}, match.get("awayTeam") or {}
    home = team_key(home_obj.get("shortName") or home_obj.get("name"))
    away = team_key(away_obj.get("shortName") or away_obj.get("name"))
    candidates = [
        event for event in events
        if str(event.get("matchDateTimeUTC") or event.get("matchDateTime") or "")[:10] == date
        and team_key((event.get("team1") or {}).get("teamName")) == home
        and team_key((event.get("team2") or {}).get("teamName")) == away
    ]
    if not candidates:
        return "UNCONFIRMED", "NO_MATCHING_OPENLIGADB_EVENT"
    if len(candidates) != 1:
        return "UNCONFIRMED", "AMBIGUOUS_OPENLIGADB_EVENTS"
    other = final_score(candidates[0])
    primary = (match.get("score") or {}).get("fullTime") or {}
    try:
        expected = int(primary["home"]), int(primary["away"])
    except (KeyError, TypeError, ValueError):
        return "UNCONFIRMED", "FOOTBALL_DATA_FINAL_SCORE_MISSING"
    if other is None:
        return "UNCONFIRMED", "OPENLIGADB_FINAL_SCORE_MISSING"
    return ("MATCH", "SCORE_AGREES") if expected == other else ("MISMATCH", "SCORE_CONFLICT")


def verified_goal_events(match: dict) -> list[dict]:
    """Use goal events only when their credited teams and total agree with the final score."""
    home_obj, away_obj = match.get("homeTeam") or {}, match.get("awayTeam") or {}
    home_id, away_id = home_obj.get("id"), away_obj.get("id")
    home_name = str(home_obj.get("shortName") or home_obj.get("name") or "").strip()
    away_name = str(away_obj.get("shortName") or away_obj.get("name") or "").strip()
    score = (match.get("score") or {}).get("fullTime") or {}
    try:
        expected_home, expected_away = int(score["home"]), int(score["away"])
    except (KeyError, TypeError, ValueError):
        return []
    raw_goals = match.get("goals")
    if not isinstance(raw_goals, list) or not raw_goals:
        return []
    events = []
    counts = {"home": 0, "away": 0}
    for goal in raw_goals:
        if not isinstance(goal, dict) or str(goal.get("type") or "").upper() == "OWN":
            return []
        team = goal.get("team") or {}
        team_id = team.get("id")
        team_name_raw = str(team.get("name") or "").strip()
        if home_id is not None and team_id == home_id:
            side, team_name = "home", home_name
        elif away_id is not None and team_id == away_id:
            side, team_name = "away", away_name
        elif team_key(team_name_raw) == team_key(home_name):
            side, team_name = "home", home_name
        elif team_key(team_name_raw) == team_key(away_name):
            side, team_name = "away", away_name
        else:
            return []
        scorer = str((goal.get("scorer") or {}).get("name") or "").strip()
        try:
            minute = int(goal["minute"])
            injury_time = goal.get("injuryTime")
            injury_time = int(injury_time) if injury_time is not None else None
        except (KeyError, TypeError, ValueError):
            return []
        if not scorer or minute < 1 or minute > 130 or (injury_time is not None and injury_time < 1):
            return []
        counts[side] += 1
        events.append({
            "scorer": scorer,
            "team": team_name,
            "minute": minute,
            "injury_time": injury_time,
            "type": str(goal.get("type") or "REGULAR").upper(),
        })
    if len(events) != expected_home + expected_away:
        return []
    if counts["home"] != expected_home or counts["away"] != expected_away:
        return []
    return sorted(events, key=lambda item: (item["minute"], item["injury_time"] or 0))


def goal_minute_label(event: dict) -> str:
    minute = str(event["minute"])
    return minute + "+" + str(event["injury_time"]) if event.get("injury_time") else minute


def call_groq(match: dict) -> dict:
    if not GROQ_KEY:
        raise RuntimeError("GROQ_API_KEY is not configured.")
    home_obj, away_obj = match.get("homeTeam") or {}, match.get("awayTeam") or {}
    home = home_obj.get("shortName") or home_obj.get("name") or ""
    away = away_obj.get("shortName") or away_obj.get("name") or ""
    score = (match.get("score") or {}).get("fullTime") or {}
    score_text = f'{score["home"]}-{score["away"]}'
    competition = (match.get("competition") or {}).get("name") or "Sepak Bola"
    match_date = str(match.get("utcDate") or "")[:10]
    half = (match.get("score") or {}).get("halfTime") or {}
    half_text = ""
    try:
        half_text = f"{int(half['home'])}-{int(half['away'])}"
    except (KeyError, TypeError, ValueError):
        pass
    home_goals, away_goals = int(score["home"]), int(score["away"])
    goal_events = verified_goal_events(match)
    goal_facts = [
        {"player": event["scorer"], "team": event["team"], "minute": goal_minute_label(event)}
        for event in goal_events
    ]
    if home_goals == away_goals:
        outcome = "hasil imbang; kedua tim berbagi poin"
    elif home_goals > away_goals:
        outcome = f"kemenangan {home}"
    else:
        outcome = f"kemenangan {away}"
    prompt = f"""
Tulis kartu berita hasil pertandingan 7.SPORT dalam Bahasa Indonesia.
FAKTA YANG BOLEH DIPAKAI SAJA:
Tanggal pertandingan: {match_date} (METADATA SAJA, JANGAN DITULIS DALAM NASKAH)
Kompetisi: {competition}
Tuan rumah: {home}
Tim tamu: {away}
Skor saat jeda: {half_text or "tidak tersedia"}
Skor akhir: {score_text}
Peristiwa gol terverifikasi dari Football-Data.org: {json.dumps(goal_facts, ensure_ascii=False)}
Kesimpulan yang boleh disebut: {outcome}.

Keluaran JSON saja dengan bentuk:
{{"title":"...","lead":"...","paragraphs":["..."]}}
Aturan ketat:
- Tulis judul ringkas, lead 1-2 kalimat, lalu dua atau tiga paragraf informatif.
- Jika skor saat jeda tersedia, sebutkan secara persis dan jelaskan siapa unggul/imbang saat jeda.
- Jika peristiwa gol tersedia, sebutkan nama pencetak gol, tim, dan menit persis sesuai daftar fakta. Jangan menambah pemain atau menit lain.
- Akhiri dengan hasil akhir dan pemenang/hasil imbang.
- Sebut kedua nama tim dan skor akhir persis {score_text}.
- Hanya nyatakan fakta dalam paket, termasuk skor jeda dan peristiwa gol yang disediakan. Jangan mengarang jalannya laga.
- DILARANG menyebut pencetak gol, menit gol, stadion, pelatih, pemain, statistik,
  peluang, penalti, kartu, cedera, kutipan, suasana, atau detail lain. Istilah
  "saat jeda" atau "babak pertama" hanya boleh dipakai untuk menyampaikan skor jeda.
- Tanggal hanya metadata. Angka yang boleh ditulis hanya skor akhir {score_text} dan skor jeda {half_text or "yang tidak tersedia"} bila ada.
- Gunakan format skor persis {score_text} untuk hasil akhir dan {half_text} untuk skor jeda bila tersedia.
- Jangan menambahkan detail jalannya pertandingan selain peristiwa gol yang tercantum dalam paket fakta.
- Jangan menambahkan angka lain atau fakta di luar paket.
- Jangan menulis klaim "dominan", "dramatis", "mengejutkan", atau penilaian performa.
- Jangan menyebut OpenLigaDB atau sumber pembanding di naskah.
"""
    payload = {
        "model": GROQ_MODEL,
        "messages": [
            {"role": "system", "content": "Anda editor hasil pertandingan 7.SPORT. Akurasi lebih penting daripada gaya. Jangan menambah fakta."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
        "max_tokens": 650,
        "response_format": {"type": "json_object"},
    }
    request = urllib.request.Request(
        GROQ_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {GROQ_KEY}",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=75) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Do not echo response bodies: keep provider details and credentials out of logs.
        raise RuntimeError(f"Groq HTTP {exc.code}") from exc
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("Groq returned no completion.")
    content = (choices[0].get("message") or {}).get("content") or ""
    try:
        result = json.loads(content)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Groq returned invalid JSON.") from exc
    return validate_article(result, match)


def validate_article(article: dict, match: dict) -> dict:
    if not isinstance(article, dict):
        raise ValueError("Article response must be an object.")
    title = str(article.get("title") or "").strip()
    lead = str(article.get("lead") or "").strip()
    paragraphs = article.get("paragraphs")
    if not title or len(title) > 140 or not lead or len(lead) > 260:
        raise ValueError("Headline or lead is missing/too long.")
    if not isinstance(paragraphs, list) or not 1 <= len(paragraphs) <= 3:
        raise ValueError("Expected one to three short paragraphs.")
    paragraphs = [str(p).strip() for p in paragraphs]
    if any(not p or len(p) > 700 for p in paragraphs):
        raise ValueError("A paragraph is empty or too long.")

    home_obj, away_obj = match.get("homeTeam") or {}, match.get("awayTeam") or {}
    home = str(home_obj.get("shortName") or home_obj.get("name") or "").strip()
    away = str(away_obj.get("shortName") or away_obj.get("name") or "").strip()
    score = (match.get("score") or {}).get("fullTime") or {}
    score_text = f'{int(score["home"])}-{int(score["away"])}'
    title_lead = (title + " " + lead).casefold()
    if home.casefold() not in title_lead or away.casefold() not in title_lead:
        raise ValueError("Headline/lead must name both teams.")
    home_score, away_score = int(score["home"]), int(score["away"])
    score_pattern = rf"(?<!\d){home_score}\s*[-–—]\s*{away_score}(?!\d)"
    if not re.search(score_pattern, title + " " + lead):
        raise ValueError("Headline/lead must include the exact final score.")

    all_text = " ".join([title, lead, *paragraphs])
    half = (match.get("score") or {}).get("halfTime") or {}
    half_score_text = ""
    try:
        half_score_text = f"{int(half['home'])}-{int(half['away'])}"
    except (KeyError, TypeError, ValueError):
        pass
    if half_score_text:
        paragraph_text = " ".join(paragraphs).casefold()
        if half_score_text not in paragraph_text or not re.search(r"jeda|babak pertama|turun minum", paragraph_text):
            raise ValueError("Available half-time score must be used with clear context.")
    goal_events = verified_goal_events(match)
    if goal_events:
        for event in goal_events:
            minute_phrase = "menit ke-" + goal_minute_label(event)
            if event["scorer"].casefold() not in all_text.casefold():
                raise ValueError("A verified scorer is missing from the article.")
            if event["team"].casefold() not in all_text.casefold():
                raise ValueError("A verified scoring team is missing from the article.")
            if minute_phrase.casefold() not in all_text.casefold():
                raise ValueError("A verified goal minute is missing from the article.")
        forbidden_pattern = (
            r"\b(pencetak gol|penalti|kartu merah|kartu kuning|cedera|stadion|pelatih|"
            r"suporter|penonton|tembakan|peluang|assist|umpan|dominasi|penguasaan bola|offside)\b"
        )
    else:
        forbidden_pattern = (
            r"\b(menit|pencetak gol|penalti|kartu merah|kartu kuning|cedera|stadion|"
            r"pelatih|suporter|penonton|tembakan|peluang|assist|umpan|dominasi|"
            r"penguasaan bola|offside|gol)\b"
        )
    forbidden = re.compile(forbidden_pattern, re.IGNORECASE)
    if forbidden.search(all_text):
        raise ValueError("Generated text contains unsupported match-detail language.")
    scrubbed = all_text.casefold().replace(home.casefold(), "").replace(away.casefold(), "")
    scrubbed = re.sub(score_pattern, "", scrubbed)
    if half_score_text:
        scrubbed = re.sub(rf"(?<!\d){re.escape(half_score_text)}(?!\d)", "", scrubbed)
    for event in goal_events:
        minute_phrase = "menit ke-" + goal_minute_label(event)
        scrubbed = scrubbed.replace(event["scorer"].casefold(), "")
        scrubbed = scrubbed.replace(event["team"].casefold(), "")
        scrubbed = re.sub(re.escape(minute_phrase), "", scrubbed, flags=re.I)
    if re.search(r"\d", scrubbed):
        raise ValueError("Generated text contains unsupported numbers.")
    home_goals, away_goals = home_score, away_score
    if home_goals == away_goals:
        if not re.search(r"imbang|seri|berbagi poin|sama kuat", all_text, re.I):
            raise ValueError("Draw article does not describe a draw.")
    else:
        winner = home if home_goals > away_goals else away
        winner_pattern = re.compile(
            rf"\b{re.escape(winner)}\b.{0,45}\b(menang|mengalahkan|menundukkan|meraih kemenangan|memetik kemenangan)\b"
            rf"|\bkemenangan\s+(?:bagi\s+)?{re.escape(winner)}\b",
            re.IGNORECASE,
        )
        if not winner_pattern.search(all_text):
            raise ValueError("Winner is not correctly described.")
    return {"title": title, "lead": lead, "paragraphs": paragraphs}


def fallback_article(match: dict) -> dict:
    """Deterministic result-only copy when the AI draft fails strict validation."""
    home_obj, away_obj = match.get("homeTeam") or {}, match.get("awayTeam") or {}
    home = str(home_obj.get("shortName") or home_obj.get("name") or "").strip()
    away = str(away_obj.get("shortName") or away_obj.get("name") or "").strip()
    score = (match.get("score") or {}).get("fullTime") or {}
    home_score, away_score = int(score["home"]), int(score["away"])
    score_text = f"{home_score}-{away_score}"
    half = (match.get("score") or {}).get("halfTime") or {}
    try:
        half_home, half_away = int(half["home"]), int(half["away"])
        half_text = f"{half_home}-{half_away}"
    except (KeyError, TypeError, ValueError):
        half_home = half_away = None
        half_text = ""
    if home_score == away_score:
        article = {
            "title": f"{home} dan {away} Berbagi Poin {score_text}",
            "lead": f"{home} dan {away} bermain imbang dengan skor akhir {score_text}.",
            "paragraphs": [f"Hasil akhir {score_text} membuat kedua tim berbagi poin."],
        }
    elif home_score > away_score:
        article = {
            "title": f"{home} Menang {score_text} atas {away}",
            "lead": f"{home} mengalahkan {away} dengan skor akhir {score_text}.",
            "paragraphs": [f"Hasil akhir {score_text} memastikan kemenangan {home}."],
        }
    else:
        article = {
            "title": f"{away} Menang {score_text} atas {home}",
            "lead": f"{away} mengalahkan {home} dengan skor akhir {score_text}.",
            "paragraphs": [f"Hasil akhir {score_text} memastikan kemenangan {away}."],
        }
    paragraphs = []
    if half_text:
        if half_home == half_away:
            paragraphs.append(f"Saat jeda, kedudukan kedua tim masih imbang {half_text}.")
        else:
            half_leader = home if half_home > half_away else away
            paragraphs.append(f"Saat jeda, {half_leader} unggul {half_text}.")
    events = verified_goal_events(match)
    if events:
        goal_details = "; ".join(
            f"{event['scorer']} ({event['team']}, menit ke-{goal_minute_label(event)})"
            for event in events
        )
        paragraphs.append("Rangkaian gol tercatat sebagai berikut: " + goal_details + ".")
    paragraphs.append(article["paragraphs"][0])
    article["paragraphs"] = paragraphs
    return validate_article(article, match)

def commons_text(value: object) -> str:
    value = html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    return re.sub(r"\s+", " ", value).strip()


def find_licensed_image(match: dict) -> dict | None:
    """Find a clearly labeled illustrative Commons photo under an approved license."""
    home_obj, away_obj = match.get("homeTeam") or {}, match.get("awayTeam") or {}
    home = str(home_obj.get("shortName") or home_obj.get("name") or "").strip()
    away = str(away_obj.get("shortName") or away_obj.get("name") or "").strip()
    queries = [f"{home} {away} football"]
    for query in queries:
        params = {
            "action": "query", "format": "json", "generator": "search",
            "gsrsearch": query, "gsrnamespace": 6, "gsrlimit": 12,
            "prop": "imageinfo", "iiprop": "url|mime|size|extmetadata", "iiurlwidth": 1600,
        }
        try:
            payload = api_json(COMMONS_API + "?" + urllib.parse.urlencode(params), timeout=8)
        except Exception as exc:
            print(f"Commons image search unavailable: {type(exc).__name__}")
            return None
        pages = ((payload or {}).get("query") or {}).get("pages") or {}
        for page in pages.values():
            title = str(page.get("title") or "")
            if re.search(r"logo|crest|emblem|badge|flag|icon|coat.of.arms", title, re.I):
                continue
            info_list = page.get("imageinfo") or []
            if not info_list:
                continue
            info = info_list[0]
            if info.get("mime") not in {"image/jpeg", "image/png", "image/webp"} or int(info.get("width") or 0) < 800:
                continue
            meta = info.get("extmetadata") or {}
            def meta_value(key: str) -> str:
                item = meta.get(key) or {}
                return commons_text(item.get("value") if isinstance(item, dict) else item)
            license_name = meta_value("LicenseShortName")
            license_url = meta_value("LicenseUrl")
            creator = meta_value("Artist") or meta_value("Credit")
            image_url = str(info.get("thumburl") or info.get("url") or "")
            page_url = str(info.get("descriptionurl") or "")
            if license_name not in ALLOWED_IMAGE_LICENSES or not license_url.startswith("https://"):
                continue
            if not image_url.startswith("https://") or not page_url.startswith("https://"):
                continue
            if license_name == "CC BY 4.0" and not creator:
                continue
            credit = f"Foto ilustrasi: {creator} · {license_name}" if creator else f"Foto ilustrasi · {license_name}"
            return {
                "image_url": image_url,
                "image_credit": credit,
                "image_page_url": page_url,
                "image_license": license_name,
                "image_license_url": license_url,
                "image_alt": f"Foto ilustrasi sepak bola untuk artikel {home} vs {away}",
                "image_is_illustrative": True,
            }
        time.sleep(0.4)
    return None


def slugify(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value.lower()).strip("-")
    return value


def already_covered(articles: list[dict], match: dict) -> bool:
    match_id = str(match.get("id"))
    home_obj, away_obj = match.get("homeTeam") or {}, match.get("awayTeam") or {}
    home = str(home_obj.get("shortName") or home_obj.get("name") or "").casefold()
    away = str(away_obj.get("shortName") or away_obj.get("name") or "").casefold()
    score = (match.get("score") or {}).get("fullTime") or {}
    score_text = f'{score.get("home")}-{score.get("away")}'
    match_date = str(match.get("utcDate") or "")[:10]
    for article in articles:
        if str(article.get("fixture_match_id") or "") == match_id:
            return True
        published = str(article.get("published_at") or "")[:10]
        try:
            age = abs((datetime.fromisoformat(published) - datetime.fromisoformat(match_date)).days)
        except ValueError:
            age = 999
        content = json.dumps(
            [article.get("title"), article.get("summary"), article.get("editorial_content")],
            ensure_ascii=False,
        ).casefold()
        if age <= 7 and home and away and home in content and away in content and score_text in content:
            return True
    return False


def make_card(match: dict, article: dict, published_at: str, image: dict | None = None) -> dict:
    home_obj, away_obj = match.get("homeTeam") or {}, match.get("awayTeam") or {}
    home = str(home_obj.get("shortName") or home_obj.get("name") or "Tuan rumah")
    away = str(away_obj.get("shortName") or away_obj.get("name") or "Tim tamu")
    competition = (match.get("competition") or {}).get("name") or "Sepak Bola"
    match_date = str(match.get("utcDate") or "")
    match_id = str(match.get("id"))
    attribution_text = (
        "Fakta hasil pertandingan berasal dari Football-Data.org dan dicocokkan "
        "dengan data OpenLigaDB (ODbL 1.0). Naskah disusun mandiri oleh redaksi "
        "7.SPORT; tidak menyalin artikel atau menggunakan foto pihak lain."
    )
    return {
        "id": f"football-data-{match_id}",
        "fixture_match_id": match_id,
        "title": article["title"],
        "source_title": f"Hasil {home} vs {away}",
        "summary": article["lead"],
        "related_clubs": [
            {"name": home, "slug": slugify(home)},
            {"name": away, "slug": slugify(away)},
        ],
        "category": competition,
        "source": "Football-Data.org · OpenLigaDB",
        "source_url": "https://www.football-data.org/",
        "published_at": published_at,
        "match_date": match_date,
        "image_url": (image or {}).get("image_url", ""),
        "image_credit": (image or {}).get("image_credit", ""),
        "image_page_url": (image or {}).get("image_page_url", ""),
        "image_license": (image or {}).get("image_license", ""),
        "image_license_url": (image or {}).get("image_license_url", ""),
        "image_alt": (image or {}).get("image_alt", ""),
        "image_is_illustrative": bool((image or {}).get("image_is_illustrative", False)),
        "language": "id",
        "source_language": "id",
        "status": "published",
        "editorial_status": "published",
        "editorial_content": article,
        "attribution": {
            "brand": "Football-Data.org · OpenLigaDB",
            "text": attribution_text,
            "url": "https://www.openligadb.de/",
        },
        "attribution_required": True,
        "license_source": "Independently written match-result summary; no third-party article text, image or logo used.",
    }


def load_existing() -> dict:
    if not OUTPUT.exists():
        return {"site": "7.SPORT", "updated_at": None, "total": 0, "articles": []}
    data = json.loads(OUTPUT.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("articles"), list):
        raise RuntimeError("community_articles.json has an invalid structure.")
    return data


def main() -> int:
    if not FIXTURES.exists():
        raise RuntimeError("fixtures.json is missing.")
    fixtures = json.loads(FIXTURES.read_text(encoding="utf-8"))
    if fixtures.get("provider") != "football-data.org":
        raise RuntimeError("Primary-feed guard failed; expected Football-Data.org.")
    finished = [m for m in fixtures.get("matches", []) if m.get("status") == "FINISHED"]
    grouped: dict[str, list[dict]] = defaultdict(list)
    for match in finished:
        grouped[str((match.get("competition") or {}).get("code") or "")].append(match)

    event_cache: dict[str, list | None] = {}
    for code, matches in grouped.items():
        shortcut = LEAGUES.get(code)
        if not shortcut:
            event_cache[code] = None
            continue
        season = season_for(str(matches[0].get("utcDate") or ""))
        try:
            events = api_json(f"{OPENLIGA_BASE}/getmatchdata/{shortcut}/{season}")
            event_cache[code] = events if isinstance(events, list) else None
        except Exception as exc:
            print(f"OpenLigaDB unavailable for {code}: {type(exc).__name__}")
            event_cache[code] = None
        time.sleep(1)

    data = load_existing()
    articles = data["articles"]
    published_ids = {str(item.get("id")) for item in articles}
    counts = {"MATCH": 0, "MISMATCH": 0, "UNCONFIRMED": 0, "PUBLISHED": 0, "FALLBACK_PUBLISHED": 0, "DUPLICATE": 0, "REFRESHED": 0, "GROQ_FAILED": 0}
    for match in finished:
        code = str((match.get("competition") or {}).get("code") or "")
        status, reason = verify_match(match, event_cache.get(code))
        counts[status] += 1
        match_id = str(match.get("id"))
        if status != "MATCH":
            print(f"HOLD {match_id}: {status}/{reason}")
            continue
        card_id = f"football-data-{match_id}"
        existing = next((item for item in articles if str(item.get("fixture_match_id") or "") == match_id), None)
        if existing:
            old_editorial = existing.get("editorial_content") or {}
            old_paragraphs = old_editorial.get("paragraphs") or []
            has_half_time = bool((match.get("score") or {}).get("halfTime"))
            old_has_half_time = any(
                isinstance(p, str) and re.search(r"jeda|babak pertama|turun minum", p, re.I)
                for p in old_paragraphs
            )
            image_license = str(existing.get("image_license") or "")
            has_approved_image = bool(existing.get("image_url")) and image_license in ALLOWED_IMAGE_LICENSES
            goal_events = verified_goal_events(match)
            old_text = json.dumps(old_editorial, ensure_ascii=False).casefold()
            old_has_goals = all(event["scorer"].casefold() in old_text for event in goal_events)
            needs_article_refresh = (has_half_time and not old_has_half_time) or (bool(goal_events) and not old_has_goals)
            needs_image_refresh = not has_approved_image
            if needs_article_refresh or needs_image_refresh:
                refreshed_article = fallback_article(match) if needs_article_refresh else old_editorial
                image = None
                if needs_image_refresh:
                    image = find_licensed_image(match)
                elif has_approved_image:
                    image = {
                        "image_url": existing.get("image_url", ""),
                        "image_credit": existing.get("image_credit", ""),
                        "image_page_url": existing.get("image_page_url", ""),
                        "image_license": existing.get("image_license", ""),
                        "image_license_url": existing.get("image_license_url", ""),
                        "image_alt": existing.get("image_alt", ""),
                        "image_is_illustrative": existing.get("image_is_illustrative", True),
                    }
                refreshed = make_card(
                    match, refreshed_article,
                    existing.get("published_at") or datetime.now(timezone.utc).isoformat(),
                    image,
                )
                existing.update(refreshed)
                counts["REFRESHED"] += 1
                print("REFRESHED " + match_id + ": half-time=" + str(needs_article_refresh) + ", licensed-image=" + str(bool(image)))
            else:
                counts["DUPLICATE"] += 1
            continue
        if card_id in published_ids or already_covered(articles, match):
            counts["DUPLICATE"] += 1
            print(f"SKIP {match_id}: already represented by a published card")
            continue
        try:
            drafted = call_groq(match)
            image = find_licensed_image(match)
            card = make_card(match, drafted, datetime.now(timezone.utc).isoformat(), image)
            articles.append(card)
            published_ids.add(card_id)
            counts["PUBLISHED"] += 1
            print(f"PUBLISHED {match_id}: {card['category']} — {card['title']}")
            time.sleep(8)
        except Exception as exc:
            print(f"AI draft rejected/unavailable for {match_id}: {type(exc).__name__}; using verified-facts template.")
            try:
                drafted = fallback_article(match)
                image = find_licensed_image(match)
                card = make_card(match, drafted, datetime.now(timezone.utc).isoformat(), image)
                articles.append(card)
                published_ids.add(card_id)
                counts["FALLBACK_PUBLISHED"] += 1
                print(f"FALLBACK_PUBLISHED {match_id}: {card['category']} — {card['title']}")
                time.sleep(1)
            except Exception as fallback_exc:
                counts["GROQ_FAILED"] += 1
                print(f"HOLD {match_id}: AI_AND_FALLBACK_FAILED/{type(fallback_exc).__name__}: {fallback_exc}")

    if counts["PUBLISHED"] or counts["FALLBACK_PUBLISHED"] or counts["REFRESHED"]:
        data["site"] = "7.SPORT"
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        data["total"] = len(articles)
        data["articles"] = articles
        OUTPUT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Summary: " + json.dumps(counts, ensure_ascii=False, sort_keys=True))
    print("Public file changed: " + ("yes" if counts["PUBLISHED"] or counts["FALLBACK_PUBLISHED"] or counts["REFRESHED"] else "no"))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
