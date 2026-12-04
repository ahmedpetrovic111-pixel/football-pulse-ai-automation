#!/usr/bin/env python3
"""Manual-only 7.SPORT Groq drafting test from independently checked match facts.
Never scrapes Instagram, never sends source URLs to Groq, never publishes news.json.
"""
from __future__ import annotations
import json, os, re, sys, time
from groq import Groq
from datetime import datetime, timezone
from pathlib import Path

OUTPUT = Path("community_match_groq_drafts.json")
API_KEY = os.getenv("GROQ_API_KEY", "").strip()
MODEL = os.getenv("GROQ_MODEL", "").strip() or "openai/gpt-oss-120b"

# Facts checked against public match-result records before drafting.
# Source URLs are retained in the private artifact for audit and are NOT sent to Groq.
MATCHES = [
    {
        "date": "2026-12-02", "competition": "Premier League",
        "home": "Chelsea", "away": "Crystal Palace", "score": "2-1",
        "goals": [
            {"player": "Jean-Philippe Mateta", "team": "Crystal Palace", "minute": "49"},
            {"player": "Levi Colwill", "team": "Chelsea", "minute": "90+4"},
            {"player": "Estêvão", "team": "Chelsea", "minute": "90+6"},
        ],
        "audit_sources": [
            "https://english.ahram.org.eg/NewsContent/6/55/583648/Sports/World/English-Premier-League-fixtures-Matchday-.aspx",
            "https://www.footballwebpages.co.uk/20261202",
            "https://www.reuters.com/sports/soccer/haaland-reaches-100-home-goals-manchester-city-return-winning-ways-2026-12-02/",
        ],
    },
    {
        "date": "2026-12-02", "competition": "Premier League",
        "home": "Liverpool", "away": "Sunderland", "score": "2-1",
        "goals": [
            {"player": "Florian Wirtz", "team": "Liverpool", "minute": "9"},
            {"player": "Wilson Isidor", "team": "Sunderland", "minute": "33"},
            {"player": "Bradley Barcola", "team": "Liverpool", "minute": "90+5"},
        ],
        "audit_sources": [
            "https://english.ahram.org.eg/NewsContent/6/55/583648/Sports/World/English-Premier-League-fixtures-Matchday-.aspx",
            "https://www.footballwebpages.co.uk/20261202",
            "https://www.reuters.com/sports/soccer/haaland-reaches-100-home-goals-manchester-city-return-winning-ways-2026-12-02/",
        ],
    },
    {
        "date": "2026-12-02", "competition": "Premier League",
        "home": "Manchester City", "away": "Leeds United", "score": "2-0",
        "goals": [
            {"player": "Enzo Fernández", "team": "Manchester City", "minute": "28"},
            {"player": "Erling Haaland", "team": "Manchester City", "minute": "40"},
        ],
        "audit_sources": [
            "https://english.ahram.org.eg/NewsContent/6/55/583648/Sports/World/English-Premier-League-fixtures-Matchday-.aspx",
            "https://www.footballwebpages.co.uk/20261202",
            "https://www.reuters.com/sports/soccer/haaland-reaches-100-home-goals-manchester-city-return-winning-ways-2026-12-02/",
        ],
    },
    {
        "date": "2026-12-02", "competition": "Premier League",
        "home": "Brentford", "away": "Arsenal", "score": "1-1",
        "goals": [
            {"player": "Eberechi Eze", "team": "Arsenal", "minute": "29"},
            {"player": "Dango Ouattara", "team": "Brentford", "minute": "88"},
        ],
        "audit_sources": [
            "https://english.ahram.org.eg/NewsContent/6/55/583648/Sports/World/English-Premier-League-fixtures-Matchday-.aspx",
            "https://www.footballwebpages.co.uk/20261202",
            "https://www.reuters.com/sports/soccer/haaland-reaches-100-home-goals-manchester-city-return-winning-ways-2026-12-02/",
        ],
    },
    {
        "date": "2026-12-02", "competition": "Premier League",
        "home": "Newcastle United", "away": "Manchester United", "score": "2-1",
        "goals": [
            {"player": "Harvey Barnes", "team": "Newcastle United", "minute": "30"},
            {"player": "Harvey Barnes", "team": "Newcastle United", "minute": "85"},
            {"player": "Luke Shaw", "team": "Manchester United", "minute": "88"},
        ],
        "audit_sources": [
            "https://www.footballwebpages.co.uk/20261202",
            "https://www.reuters.com/sports/soccer/haaland-reaches-100-home-goals-manchester-city-return-winning-ways-2026-12-02/",
        ],
    },
    {
        "date": "2026-12-02", "competition": "LaLiga",
        "home": "Real Sociedad", "away": "Real Madrid", "score": "0-4",
        "goals": [
            {"player": "Eduardo Camavinga", "team": "Real Madrid", "minute": "51"},
            {"player": "Antonio Rüdiger", "team": "Real Madrid", "minute": "65"},
            {"player": "Arda Güler", "team": "Real Madrid", "minute": "71"},
            {"player": "Vinícius Júnior", "team": "Real Madrid", "minute": "76"},
        ],
        "audit_sources": [
            "https://aroundprague.cz/en/news/sport/who-won-real-sociedad-vs-real-madrid-madrid-win-4-0-as-guler-scores-and-sets-up",
            "https://www.livescores.com/football/2026-12-02/",
        ],
    },
    {
        "date": "2026-12-02", "competition": "Premier League",
        "home": "Hull City", "away": "Nottingham Forest", "score": "1-1",
        "goals": [
            {"player": "Ryan Yates", "team": "Nottingham Forest", "minute": "43"},
            {"player": "Oliver McBurnie", "team": "Hull City", "minute": "45+10"},
        ],
        "audit_sources": [
            "https://www.footballwebpages.co.uk/match/2026-2027/premier-league/hull-city/nottingham-forest/566666",
            "https://fbref.com/en/matches/91466e31/Hull-City-Nottingham-Forest-December-2-2026-Premier-League",
        ],
    },
    {
        "date": "2026-12-02", "competition": "Coppa Italia",
        "home": "Como 1907", "away": "Cremonese", "score": "0-2",
        "goals": [
            {"player": "Felipe Jack", "team": "Cremonese", "minute": "70"},
            {"player": "Berti", "team": "Cremonese", "minute": "88"},
        ],
        "audit_sources": [
            "https://www.comofootball.com/en/como-1907-cremonese-0-2-match-report-coppa-italia/",
            "https://www.livescores.com/football/2026-12-02/",
        ],
    },
    {
        "date": "2026-12-02", "competition": "KNVB Beker",
        "home": "Fortuna Sittard", "away": "FC Twente", "score": "1-0",
        "goals": [
            {"player": "Anthony Descotte", "team": "Fortuna Sittard", "minute": "68"},
        ],
        "audit_sources": [
            "https://www.vi.nl/wedstrijden/2026-12-02/fortuna-sittard-vs-fc-twente",
            "https://www.livescores.com/football/2026-12-02/",
        ],
    },
    {
        "date": "2026-12-02", "competition": "Premier League",
        "home": "Bournemouth", "away": "Brighton", "score": "0-0",
        "goals": [],
        "audit_sources": [
            "https://www.livescores.com/football/2026-12-02/",
            "https://football-fixtures.co.uk/results/2026-12-02",
        ],
    },
    {
        "date": "2026-12-02", "competition": "Premier League",
        "home": "Aston Villa", "away": "Everton", "score": "2-1",
        "goals": [
            {"player": "Jake O'Brien", "team": "Everton", "minute": "7"},
            {"player": "João Gomes", "team": "Aston Villa", "minute": "60"},
            {"player": "Brian Madjo", "team": "Aston Villa", "minute": "75"},
        ],
        "audit_sources": [
            "https://www.premierleague.com/en/news/4781781/aston-villa-2-1-everton",
            "https://www.livescores.com/football/2026-12-02/",
        ],
    },
    {
        "date": "2026-12-02", "competition": "LaLiga",
        "home": "Barcelona", "away": "Atlético Madrid", "score": "2-1",
        "goals": [
            {"player": "Raphinha", "team": "Barcelona", "minute": "27"},
            {"player": "Lamine Yamal", "team": "Barcelona", "minute": "50"},
            {"player": "Jonathan David", "team": "Atlético Madrid", "minute": "88"},
        ],
        "audit_sources": [
            "https://www.laliga.com/en-ES/match/temporada-2026-2027-laliga-ea-sports-fc-barcelona-atletico-de-madrid-23",
            "https://www.livescores.com/football/2026-12-02/",
        ],
    },
]

def clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()

def score_progression(match):
    def minute_order(value):
        parts = str(value).split("+", 1)
        return int(parts[0]) + (int(parts[1]) if len(parts) == 2 else 0)

    home_score = 0
    away_score = 0
    timeline = []
    for goal in sorted(match["goals"], key=lambda item: minute_order(item["minute"])):
        if goal["team"] == match["home"]:
            home_score += 1
        elif goal["team"] == match["away"]:
            away_score += 1
        else:
            raise ValueError(f"Tim pencetak gol tidak cocok: {goal['team']}")
        timeline.append({
            "minute": goal["minute"],
            "scorer": goal["player"],
            "team": goal["team"],
            "score_after_goal": f"{home_score}-{away_score}",
        })
    if f"{home_score}-{away_score}" != match["score"]:
        raise ValueError(
            f"Skor hasil hitung {home_score}-{away_score} tidak cocok "
            f"dengan skor akhir {match['score']}"
        )
    return timeline


# Claims outside this allowlist are not supported by the input facts.
# Reject a generated draft if it introduces common categories of unsupported detail.
UNSUPPORTED_CLAIM_PATTERNS = {
    "venue_or_location": re.compile(
        r"\b(?:stadion|arena|lapangan|old beckford road|road|street|avenue|"
        r"markas|berlangsung di|digelar di|bertempat di)\b", re.IGNORECASE
    ),
    # Reject every points/table claim, including subtle phrasing such as
    # "menambah satu poin". Match facts supplied to the model contain no table data.
    "table_or_points": re.compile(r"\b(?:klasemen|papan klasemen|posisi liga|poin)\b", re.IGNORECASE),
    "crowd_or_weather": re.compile(
        r"\b(?:penonton|suporter|pendukung|cuaca|hujan|angin kencang)\b", re.IGNORECASE
    ),
    "unsupported_match_narrative": re.compile(
        r"\b(?:mendominasi|penguasaan bola|peluang|tembakan|serangan|"
        r"taktik|strategi|kartu kuning|kartu merah|cedera|wasit|var|"
        r"bertahan|pertahanan|menjaga pertahanan|menutup ruang|babak reguler|"
        r"waktu reguler|sepanjang laga|jalannya pertandingan)\b", re.IGNORECASE
    ),
}


EQUALIZER_LANGUAGE = re.compile(
    r"\b(?:menyamakan kedudukan|menyamakan skor|menyeimbangkan kedudukan|"
    r"menyeimbangkan skor|membuat kedudukan imbang|membuat skor imbang|"
    r"menjadikan kedudukan imbang|menjadikan skor imbang|gol penyama kedudukan)\b",
    re.IGNORECASE,
)


def audit_scorer_minute_pairs(article, match):
    fields = [clean(article.get("title")), clean(article.get("lead"))]
    paragraphs = article.get("paragraphs", [])
    if isinstance(paragraphs, list):
        fields.extend(clean(p) for p in paragraphs if isinstance(p, str))
    full_text = " ".join(fields)
    # Check sentence-level associations: a scorer named in a sentence that
    # includes a goal minute must be paired with one of that player's verified minutes.
    sentences = re.split(r"(?<=[.!?])\s+", full_text)
    expected = {}
    for goal in match["goals"]:
        expected.setdefault(goal["player"].casefold(), set()).add(str(goal["minute"]))
    minute_pattern = re.compile(r"\bmenit(?:\s+ke)?(?:\s+tambahan)?[- ]?(\d{1,3}(?:\+\d{1,2})?)\b", re.IGNORECASE)
    for sentence in sentences:
        minute_mentions = set(minute_pattern.findall(sentence))
        if not minute_mentions:
            continue
        lowered = sentence.casefold()
        for player, valid_minutes in expected.items():
            if player in lowered and not (minute_mentions & valid_minutes):
                return ["scorer_minute_mismatch"]
    return []


def audit_generated_article(article, progression, match):
    fields = [clean(article.get("title")), clean(article.get("lead"))]
    paragraphs = article.get("paragraphs", [])
    if isinstance(paragraphs, list):
        fields.extend(clean(p) for p in paragraphs if isinstance(p, str))
    full_text = " ".join(fields)
    violations = [
        category for category, pattern in UNSUPPORTED_CLAIM_PATTERNS.items()
        if pattern.search(full_text)
    ]

    allowed_scores = {match["score"], "0-0"}
    allowed_scores.update(item["score_after_goal"] for item in progression)
    for left, right in re.findall(r"(?<![\d-])(\d{1,2})\s*[-–:]\s*(\d{1,2})(?![\d-])", full_text):
        if f"{left}-{right}" not in allowed_scores:
            violations.append("unsupported_score_claim")
            break

    for goal in match["goals"]:
        if goal["player"].casefold() not in full_text.casefold():
            violations.append("missing_verified_scorer")
            break
        minute = str(goal["minute"])
        if not re.search(rf"\bmenit(?:\s+ke)?(?:\s+tambahan)?[- ]?{re.escape(minute)}\b", full_text, re.IGNORECASE):
            violations.append("missing_verified_goal_minute")
            break

    tied_score_exists = any(
        int(item["score_after_goal"].split("-")[0])
        == int(item["score_after_goal"].split("-")[1])
        for item in progression
    )
    if not tied_score_exists and EQUALIZER_LANGUAGE.search(full_text):
        violations.append("incorrect_equalizer_language")
    violations.extend(audit_scorer_minute_pairs(article, match))
    return sorted(set(violations))


def draft_one(match):
    if match["score"] == "0-0" and not match["goals"]:
        return {
            "status": "draft_created",
            "article": {
                "title": f"{match['home']} dan {match['away']} Berakhir Imbang 0-0",
                "lead": (
                    f"{match['home']} dan {match['away']} bermain imbang 0-0 "
                    f"dalam pertandingan {match['competition']} pada {match['date']}."
                ),
                "paragraphs": [
                    f"Pertandingan {match['home']} melawan {match['away']} "
                    "berakhir tanpa gol dengan skor 0-0.",
                    "Tidak ada pencetak gol yang tercatat dalam data pertandingan "
                    "yang menjadi dasar draf ini."
                ],
            },
            "generation_method": "deterministic_verified_facts",
        }

    facts = {
        "date": match["date"], "competition": match["competition"],
        "home_team": match["home"], "away_team": match["away"],
        "final_score": match["score"], "goals": match["goals"],
        "score_progression": score_progression(match),
    }
    prompt = (
        "Tulis satu draf berita sepak bola orisinal berbahasa Indonesia untuk 7.SPORT "
        "berdasarkan FAKTA JSON berikut saja. Jangan mencari atau menambahkan fakta "
        "dari ingatan. Setiap klaim faktual harus dapat ditelusuri langsung ke JSON. "
        "JANGAN menyebut stadion, nama tempat, kota, lokasi, markas, jumlah penonton, "
        "suporter, cuaca, kondisi klasemen, posisi liga, atau dampak perolehan poin. "
        "JANGAN menambahkan statistik, kutipan, jalannya pertandingan, peluang, "
        "tembakan, dominasi, taktik, strategi, cedera, kartu, keputusan wasit, motif, "
        "atau reaksi yang tidak tercantum. Jika informasi tidak tersedia, hilangkan "
        "sama sekali; jangan mengisi kekosongan dengan tebakan atau pengetahuan umum. "
        "Gunakan nama dan menit pencetak gol persis seperti data. "
        "Ikuti score_progression sebagai urutan dan skor setelah setiap gol yang sudah dihitung program; jangan mengubahnya. "
        "Pasangkan setiap nama pencetak gol hanya dengan menit gol milik pemain itu; jangan mengaitkan pemain lain dengan menit tersebut. "
        "WAJIB susun urutan gol secara kronologis dan hitung perubahan skor setelah "
        "setiap gol sebelum menulis narasi. Jangan menyebut gol sebagai penyama "
        "kedudukan kecuali skor benar-benar imbang setelah gol itu. Jika gol hanya "
        "memperkecil selisih, tulis 'memperkecil ketertinggalan'. "
        "Menit 90+N selalu merupakan waktu tambahan babak kedua; jangan pernah "
        "menyebutnya tambahan babak pertama. Jangan menebak babak jika data menit "
        "tidak cukup untuk menyimpulkannya. Hindari frasa 'menyamakan kedudukan' "
        "jika hasil hitung skor tidak imbang. "
        "Buat judul informatif, lead ringkas, dan 2-3 paragraf. "
        "Hindari bahasa sensasional. Dilarang menyebut atau menebak venue/lokasi "
        "pertandingan dalam bentuk apa pun, termasuk nama stadion atau nama jalan. "
        "Jangan menambahkan kalimat penutup tentang klasemen, poin, atau posisi liga. "
        "Gunakan hanya informasi yang tersedia; artikel singkat berbasis fakta lebih "
        "baik daripada narasi panjang yang mengarang detail. "
        "Kembalikan JSON valid saja dengan bentuk "
        '{"title":"...","lead":"...","paragraphs":["...","..."]}.\n'
        + json.dumps(facts, ensure_ascii=False)
    )
    body = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": "Anda penulis berita 7.SPORT yang disiplin pada fakta. Dilarang mengarang."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
        "max_tokens": 900,
    }
    try:
        # Use Groq's official SDK instead of generic Python urllib requests.
        # The previous Python-urllib signature was rejected by Cloudflare (1010).
        client = Groq(api_key=API_KEY, timeout=90, max_retries=0)
        response = None
        # A short bounded retry handles transient TPM/RPM windows without
        # repeatedly regenerating already-successful matches.
        for attempt in range(4):
            try:
                response = client.chat.completions.create(**body)
                break
            except Exception as request_error:
                status_code = getattr(request_error, "status_code", None)
                if status_code != 429 or attempt == 3:
                    raise
                headers = getattr(request_error, "response", None)
                headers = getattr(headers, "headers", {}) or {}
                retry_after = headers.get("retry-after") or headers.get("Retry-After")
                try:
                    wait_seconds = max(60, int(float(retry_after))) if retry_after else 60 * (attempt + 1)
                except (TypeError, ValueError):
                    wait_seconds = 60 * (attempt + 1)
                print(f"Rate limit Groq; jeda {wait_seconds} detik sebelum percobaan ulang.")
                time.sleep(wait_seconds)
        content = response.choices[0].message.content or ""
        start, end = content.find("{"), content.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("Respons Groq bukan JSON.")
        article = json.loads(content[start:end + 1])
        if not clean(article.get("title")) or not clean(article.get("lead")):
            raise ValueError("Judul atau lead kosong.")
        if not isinstance(article.get("paragraphs"), list) or len(article["paragraphs"]) < 2:
            raise ValueError("Paragraf artikel kurang dari dua.")
        violations = audit_generated_article(article, facts["score_progression"], match)
        if violations:
            return {
                "status": "rejected_unverified_claims",
                "reason": "Draf memuat kategori klaim yang tidak didukung fakta: "
                          + ", ".join(violations),
                # Retain rejected text only in the private, short-lived artifact
                # so the editor can inspect the exact phrase that triggered the audit.
                # This is never published or written to news.json.
                "article": article,
            }
        return {"status": "draft_created", "article": article}
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        detail = clean(getattr(exc, "message", "") or str(exc))[:700]
        prefix = f"Groq HTTP {status}: " if status else "Groq SDK: "
        return {"status": "failed", "reason": prefix + detail}

def main():
    if not API_KEY:
        raise RuntimeError("Secret GROQ_API_KEY belum tersedia; jangan tempelkan key ke log atau chat.")
    requested = [clean(x).casefold() for x in os.getenv("MATCH_FILTER", "").split(",") if clean(x)]
    selected = [
        match for match in MATCHES
        if not requested or match["home"].casefold() in requested
    ]
    unknown = sorted(set(requested) - {match["home"].casefold() for match in MATCHES})
    if unknown:
        raise ValueError("MATCH_FILTER memuat nama tim yang tidak dikenal: " + ", ".join(unknown))
    if not selected:
        raise ValueError("MATCH_FILTER tidak memilih pertandingan apa pun.")

    results = []
    for index, match in enumerate(selected):
        if index:
            # Space requests to reduce the chance of hitting the free-tier TPM window.
            time.sleep(12)
        print(f"Menyusun draf: {match['home']} vs {match['away']}")
        results.append({
            "match": {k: v for k, v in match.items() if k != "audit_sources"},
            "groq": draft_one(match),
            "audit_sources": match["audit_sources"],
        })
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": MODEL,
        "draft_count": sum(x["groq"]["status"] == "draft_created" for x in results),
        "selected_match_count": len(selected),
        "match_filter": [match["home"] for match in selected],
        "matches": results,
        "publication": "PRIVATE DRAFT ONLY. No publication; news.json untouched.",
        "source_policy": "Only checked match facts are sent to Groq; source URLs are retained privately and not sent to Groq.",
    }
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Draf berhasil: {payload['draft_count']}/{len(results)} pertandingan terpilih")
    for item in results:
        if item["groq"]["status"] != "draft_created":
            print(f"GAGAL {item['match']['home']} vs {item['match']['away']}: {item['groq'].get('reason', 'alasan tidak tersedia')}")
    print(f"Artifact lokal: {OUTPUT}")
    # Keep the job green so the diagnostic artifact can be uploaded even if Groq rejects requests.
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print("ERROR:", clean(exc), file=sys.stderr)
        raise SystemExit(1)
