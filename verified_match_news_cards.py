#!/usr/bin/env python3
"""Publish 7.SPORT match-result cards only after Football-Data.org/OpenLigaDB agree.

OpenLigaDB is a facts-only comparator. Its raw payload is never stored or sent to
Groq. Groq receives only the verified fixture date, competition, teams and score.
No third-party article text, images, logos, scorers or match narrative are used.
"""
from __future__ import annotations

import json
import os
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
USER_AGENT = "7SPORT-Verified-Match-News/1.0 (+https://petrovic111-football-pulse-ai.static.hf.space/)"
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


def api_json(url: str) -> object:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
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
    home_goals, away_goals = int(score["home"]), int(score["away"])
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
Skor akhir: {score_text}
Kesimpulan yang boleh disebut: {outcome}.

Keluaran JSON saja dengan bentuk:
{{"title":"...","lead":"...","paragraphs":["..."]}}
Aturan ketat:
- Tulis judul ringkas dan lead 1-2 kalimat, lalu satu paragraf pendek.
- Sebut kedua nama tim dan skor akhir persis {score_text}.
- Hanya nyatakan hasil akhir dan siapa menang/berbagi poin. Jangan mengarang jalannya laga.
- DILARANG menyebut pencetak gol, menit gol, stadion, pelatih, pemain, statistik,
  peluang, babak, penalti, kartu, cedera, kutipan, suasana, atau detail lain.
- Tanggal hanya metadata. Jangan menulis tanggal, tahun, atau angka apa pun dalam judul/lead/paragraf selain skor akhir {score_text}.
- Jangan menuliskan skor sebagai angka terpisah; gunakan format persis {score_text}.
- Hindari kata "gol" dan semua istilah jalannya pertandingan; cukup hasil akhir.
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
    if not isinstance(paragraphs, list) or not 1 <= len(paragraphs) <= 2:
        raise ValueError("Expected one or two short paragraphs.")
    paragraphs = [str(p).strip() for p in paragraphs]
    if any(not p or len(p) > 360 for p in paragraphs):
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
    forbidden = re.compile(
        r"\b(menit|pencetak gol|babak|penalti|kartu merah|kartu kuning|cedera|"
        r"stadion|pelatih|suporter|penonton|tembakan|peluang|assist|umpan|"
        r"dominasi|penguasaan bola|offside|gol)\b",
        re.IGNORECASE,
    )
    if forbidden.search(all_text):
        raise ValueError("Generated text contains unsupported match-detail language.")
    scrubbed = all_text.casefold().replace(home.casefold(), "").replace(away.casefold(), "")
    scrubbed = re.sub(score_pattern, "", scrubbed)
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
    return validate_article(article, match)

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


def make_card(match: dict, article: dict, published_at: str) -> dict:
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
        "image_url": "",
        "image_credit": "",
        "image_page_url": "",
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
    counts = {"MATCH": 0, "MISMATCH": 0, "UNCONFIRMED": 0, "PUBLISHED": 0, "FALLBACK_PUBLISHED": 0, "DUPLICATE": 0, "GROQ_FAILED": 0}
    for match in finished:
        code = str((match.get("competition") or {}).get("code") or "")
        status, reason = verify_match(match, event_cache.get(code))
        counts[status] += 1
        match_id = str(match.get("id"))
        if status != "MATCH":
            print(f"HOLD {match_id}: {status}/{reason}")
            continue
        card_id = f"football-data-{match_id}"
        if card_id in published_ids or already_covered(articles, match):
            counts["DUPLICATE"] += 1
            print(f"SKIP {match_id}: already represented by a published card")
            continue
        try:
            drafted = call_groq(match)
            card = make_card(match, drafted, datetime.now(timezone.utc).isoformat())
            articles.append(card)
            published_ids.add(card_id)
            counts["PUBLISHED"] += 1
            print(f"PUBLISHED {match_id}: {card['category']} — {card['title']}")
            time.sleep(8)
        except Exception as exc:
            print(f"AI draft rejected/unavailable for {match_id}: {type(exc).__name__}; using verified-facts template.")
            try:
                drafted = fallback_article(match)
                card = make_card(match, drafted, datetime.now(timezone.utc).isoformat())
                articles.append(card)
                published_ids.add(card_id)
                counts["FALLBACK_PUBLISHED"] += 1
                print(f"FALLBACK_PUBLISHED {match_id}: {card['category']} — {card['title']}")
                time.sleep(1)
            except Exception as fallback_exc:
                counts["GROQ_FAILED"] += 1
                print(f"HOLD {match_id}: AI_AND_FALLBACK_FAILED/{type(fallback_exc).__name__}: {fallback_exc}")

    if counts["PUBLISHED"] or counts["FALLBACK_PUBLISHED"]:
        data["site"] = "7.SPORT"
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        data["total"] = len(articles)
        data["articles"] = articles
        OUTPUT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Summary: " + json.dumps(counts, ensure_ascii=False, sort_keys=True))
    print("Public file changed: " + ("yes" if counts["PUBLISHED"] else "no"))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
