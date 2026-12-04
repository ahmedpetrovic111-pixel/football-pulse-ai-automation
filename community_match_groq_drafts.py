#!/usr/bin/env python3
"""Manual-only 7.SPORT Groq drafting test from independently checked match facts.
Never scrapes Instagram, never sends source URLs to Groq, never publishes news.json.
"""
from __future__ import annotations
import json, os, re, sys, time, urllib.request, urllib.error
from groq import Groq
from datetime import datetime, timezone
from pathlib import Path

OUTPUT = Path("community_match_groq_drafts.json")
API_KEY = os.getenv("GROQ_API_KEY", "").strip()
MODEL = os.getenv("GROQ_MODEL", "").strip() or "openai/gpt-oss-120b"
REDACTION_REPO = "ahmedpetrovic111-pixel/football-pulse-ai-frontend"
REDACTION_TOKEN = os.getenv("REDACTION_REPO_TOKEN", "").strip()

# Facts checked against public match-result records before drafting.
# Source URLs are retained in the private review issue for audit and are NOT sent to Groq.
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
            "https://www.liverpoolfc.com/matches/mens-team/liverpool-v-sunderland-english-premier-league-20261202",
            "https://www.footballwebpages.co.uk/match/2026-2027/premier-league/liverpool/sunderland/566667",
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

def parse_match_filter(raw_value, matches=None):
    """Parse team names from the workflow input, including simple Indonesian phrasing."""
    matches = MATCHES if matches is None else matches
    known = {match["home"].casefold(): match["home"] for match in matches}
    requested = []
    unknown = []
    for item in str(raw_value or "").split(","):
        value = clean(item).casefold()
        # Accept common labels users may type into the manual workflow field.
        value = re.sub(
            r"^(?:(?:match\s+filter|filter\s+pertandingan|pilih\s+pertandingan)"
            r"(?:\s+dengan)?|tim|team)\s+",
            "",
            value,
            flags=re.IGNORECASE,
        ).strip()
        value = re.sub(r"^(?:dengan|untuk)\s+", "", value).strip()
        value = re.sub(r"\s+(?:saja|please)$", "", value).strip()
        if not value:
            continue
        if value in known:
            canonical = known[value]
            if canonical not in requested:
                requested.append(canonical)
        else:
            unknown.append(value)
    return requested, sorted(set(unknown))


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


def goal_minute_is_mentioned(text, minute):
    """Accept numeric stoppage time and explicit added-minute + half wording."""
    minute = str(minute)
    if "+" not in minute:
        return bool(re.search(
            rf"\bmenit(?:\s+ke)?[- ]?{re.escape(minute)}\b",
            text, re.IGNORECASE
        ))
    base, added = minute.split("+", 1)
    numeric = re.search(
        rf"\b{re.escape(base)}\s*\+\s*{re.escape(added)}\b",
        text
    )
    half = "pertama" if base == "45" else "kedua" if base == "90" else None
    wording = False
    if half:
        wording = re.search(
            rf"\bmenit\s+tambahan\s+(?:ke[- ]?)?{re.escape(added)}"
            rf"\s+babak\s+{half}\b",
            text, re.IGNORECASE
        )
    return bool(numeric or wording)


def audit_scorer_minute_pairs(article, match):
    fields = [clean(article.get("title")), clean(article.get("lead"))]
    paragraphs = article.get("paragraphs", [])
    if isinstance(paragraphs, list):
        fields.extend(clean(p) for p in paragraphs if isinstance(p, str))
    full_text = " ".join(fields)
    # Check sentence-level associations: a scorer named in a sentence that
    # includes a goal minute must be paired with one of that player's verified minutes.
    sentences = re.split(r"(?<=[.!?])\s+", full_text)
    for sentence in sentences:
        for goal in match["goals"]:
            if goal["player"].casefold() in sentence.casefold():
                if re.search(r"\bmenit\b", sentence, re.IGNORECASE) and not goal_minute_is_mentioned(sentence, goal["minute"]):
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
        if not goal_minute_is_mentioned(full_text, minute):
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
                # Rejected text is retained only in the private review issue.
                # It is never printed to public workflow logs or written to news.json.
                "article": article,
            }
        return {"status": "draft_created", "article": article}
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        detail = clean(getattr(exc, "message", "") or str(exc))[:700]
        prefix = f"Groq HTTP {status}: " if status else "Groq SDK: "
        return {"status": "failed", "reason": prefix + detail}


def build_private_issue_body(payload):
    """Render generated drafts and audit links for the private editorial issue."""
    lines = [
        "## STATUS: DRAF INTERNAL — BELUM BOLEH TERBIT",
        "",
        "Draf ini disimpan hanya sebagai issue pada repo privat.",
        "Tidak ada publikasi ke website, tidak ada perubahan pada news.json, dan tidak ada artifact berisi teks draf pada repo publik.",
        "",
        f"**Dibuat:** {payload.get('generated_at', 'waktu tidak tersedia')}",
        f"**Model:** {payload.get('model', MODEL)}",
        f"**Draf lolos audit:** {payload.get('draft_count', 0)} / {payload.get('selected_match_count', 0)}",
        "",
    ]
    for index, item in enumerate(payload.get("matches", []), start=1):
        match = item.get("match", {})
        result = item.get("groq", {})
        article = result.get("article") or {}
        lines.extend([
            "---", "",
            f"## {index}. {match.get('home', '?')} {match.get('score', '?')} {match.get('away', '?')}",
            f"**Kompetisi:** {match.get('competition', '?')}  ",
            f"**Tanggal:** {match.get('date', '?')}  ",
            f"**Status audit:** {result.get('status', 'unknown')}",
            "",
        ])
        if result.get("reason"):
            lines.extend([f"**Catatan audit:** {result['reason']}", ""])
        if article:
            lines.extend([
                f"**Judul:** {article.get('title', '')}", "",
                f"**Lead:** {article.get('lead', '')}", "",
                "**Isi:**",
            ])
            lines.extend(f"- {paragraph}" for paragraph in article.get("paragraphs", []))
            lines.append("")
        if item.get("audit_sources"):
            lines.append("**Sumber audit (untuk redaksi):**")
            lines.extend(f"- {url}" for url in item["audit_sources"])
            lines.append("")
    lines.extend([
        "---", "", "## Checklist redaksi",
        "- [ ] Verifikasi ulang skor, pencetak gol, menit, dan kompetisi.",
        "- [ ] Periksa bahasa Indonesia dan hapus pengulangan.",
        "- [ ] Jangan menambahkan statistik, kutipan, atau narasi tanpa sumber.",
        "- [ ] Pastikan atribusi dan tautan sumber tersedia pada artikel final.",
        "- [ ] Keputusan publikasi dilakukan manual, terpisah dari workflow.",
        "",
        "**Pengingat:** issue ini privat. Jangan salin draf ke repo publik, artifact publik, atau news.json sebelum persetujuan redaksi.",
    ])
    return "\n".join(lines)


def create_private_review_issue(payload, token):
    """Send draft text only to the explicitly configured private repository."""
    if not token:
        raise RuntimeError("Secret REDACTION_REPO_TOKEN belum tersedia; draf tidak boleh disimpan ke repo/artifact publik.")
    title = "RUANG REDAKSI 7.SPORT — " + str(payload.get("generated_at", "Draf baru")).replace(":", "-")
    data = json.dumps({
        "title": title,
        "body": build_private_issue_body(payload),
    }, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        f"https://api.github.com/repos/{REDACTION_REPO}/issues",
        data=data,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "7SPORT-private-editorial-workflow",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Gagal menyimpan ke ruang redaksi privat (HTTP {exc.code}): {detail}") from exc
    url = result.get("html_url")
    if not url:
        raise RuntimeError("GitHub tidak mengembalikan URL issue ruang redaksi privat.")
    return url


def main():
    if not REDACTION_TOKEN:
        raise RuntimeError("Secret REDACTION_REPO_TOKEN belum tersedia. Tidak akan membuat draf di repo/artifact publik.")
    if not API_KEY:
        raise RuntimeError("Secret GROQ_API_KEY belum tersedia; jangan tempelkan key ke log atau chat.")
    requested, unknown = parse_match_filter(os.getenv("MATCH_FILTER", ""))
    selected = [
        match for match in MATCHES
        if not requested or match["home"] in requested
    ]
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
    issue_url = create_private_review_issue(payload, REDACTION_TOKEN)
    print(f"Ruang redaksi privat berhasil dibuat: {issue_url}")
    print("Teks draf tidak dicetak ke log dan tidak diunggah sebagai artifact publik.")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print("ERROR:", clean(exc), file=sys.stderr)
        raise SystemExit(1)
