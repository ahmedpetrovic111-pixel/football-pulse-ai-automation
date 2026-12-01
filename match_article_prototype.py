#!/usr/bin/env python3
"""Manual-only 7.SPORT match article prototype. Never writes news.json."""
# Controlled first-run revision: this file change triggers one isolated CI test.
from __future__ import annotations
import argparse, html, json, os, re, sys, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from ai_provider_fallback import generate_with_fallback

FIXTURES_URL = "https://raw.githubusercontent.com/ahmedpetrovic111-pixel/football-pulse-ai-automation/main/fixtures.json"
OUTPUT = Path("match_news_drafts.json")
DEFAULT_MATCH_ID = 558511
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
USER_AGENT = "7SPORT-match-article-prototype/1.0 (editorial verification)"

def get_json(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=40) as response:
        return json.loads(response.read().decode("utf-8"))

def clean(value):
    value = html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    return re.sub(r"\s+", " ", value).strip()

def load_match(match_id):
    payload = get_json(FIXTURES_URL)
    matches = payload.get("matches")
    if not isinstance(matches, list):
        raise RuntimeError("fixtures.json tidak memiliki daftar pertandingan.")
    match = next((item for item in matches if int(item.get("id", -1)) == match_id), None)
    if not match:
        raise RuntimeError(f"ID pertandingan {match_id} tidak ditemukan di fixtures.json.")
    if match.get("status") not in {"FINISHED", "AWARDED"}:
        raise RuntimeError("Pertandingan belum selesai; artikel ditahan.")
    score = (match.get("score") or {}).get("fullTime") or {}
    if score.get("home") is None or score.get("away") is None:
        raise RuntimeError("Skor akhir tidak lengkap; artikel ditahan.")
    return match

def fetch_match_detail(match):
    """Fetch the detailed match record, including goals, from football-data.org."""
    token = os.environ.get("FOOTBALL_DATA_TOKEN", "").strip()
    if not token:
        raise RuntimeError("Secret FOOTBALL_DATA_TOKEN belum tersedia untuk data detail pertandingan.")
    url = f"https://api.football-data.org/v4/matches/{int(match['id'])}"
    req = urllib.request.Request(
        url,
        headers={"X-Auth-Token": token, "X-Unfold-Goals": "true", "User-Agent": USER_AGENT},
    )
    try:
        with urllib.request.urlopen(req, timeout=35) as response:
            detail = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"football-data.org detail HTTP {exc.code}: {body}") from exc
    if int(detail.get("id", -1)) != int(match["id"]):
        raise RuntimeError("ID dari endpoint detail tidak cocok dengan fixtures.json.")
    base_score = (match.get("score") or {}).get("fullTime") or {}
    detail_score = (detail.get("score") or {}).get("fullTime") or {}
    if detail_score.get("home") != base_score.get("home") or detail_score.get("away") != base_score.get("away"):
        raise RuntimeError("Skor endpoint detail berbeda dari fixtures.json; pertandingan ditahan.")
    return detail


def groq_grounded_report(match, detail):
    """Use Groq GPT-OSS browser search as a research fallback when Gemini is unavailable."""
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key:
        raise RuntimeError("Secret GROQ_API_KEY belum tersedia untuk riset web.")
    home = (match.get("homeTeam") or {}).get("name", "")
    away = (match.get("awayTeam") or {}).get("name", "")
    score = (match.get("score") or {}).get("fullTime") or {}
    goals = detail.get("goals") or []
    known_goals = [
        {
            "scorer": ((g.get("scorer") or {}).get("name") or ""),
            "team": ((g.get("team") or {}).get("name") or ""),
            "minute": (str(g.get("minute")) + (("+" + str(g.get("injuryTime"))) if g.get("injuryTime") else "")) if g.get("minute") is not None else "",
            "injuryTime": g.get("injuryTime"),
            "type": g.get("type"),
        }
        for g in goals if isinstance(g, dict)
    ]
    prompt = f"""
Lakukan riset web aktual untuk pertandingan yang sudah selesai ini. Gunakan browser search.
Pertandingan: {home} vs {away}; skor {score.get('home')}-{score.get('away')}.
Kompetisi: {(match.get('competition') or {}).get('name','')}; tanggal UTC: {match.get('utcDate','')}.
Data pertandingan dari API sepak bola (jadikan acuan skor dan daftar gol, bukan satu-satunya sumber):
{json.dumps({'venue': detail.get('venue'), 'goals': known_goals}, ensure_ascii=False)}
Cari dan buka minimal satu sumber resmi klub/kompetisi serta satu media olahraga independen kredibel.
Cocokkan hasil pertandingan. Jangan membuat URL, nama sumber, fakta, kutipan, atau statistik.
Temukan minimal satu sumber resmi dan minimal satu sumber independen. Usahakan dua media independen. Jika menit gol berbeda antar sumber, isi minute dengan string kosong untuk gol yang diperselisihkan dan jelaskan sumber mana yang berbeda. Jangan menyamakan menit yang berbeda.
Buat artikel orisinal Bahasa Indonesia hanya dari fakta yang dapat didukung sumber.
Kembalikan JSON saja:
{{
 "match_facts": {{
  "home_team":"", "away_team":"", "score_home":0, "score_away":0,
  "venue":"", "goals":[{{"scorer":"","team":"","minute":0}}],
  "key_events":[], "verification_notes":""
 }},
 "article": {{"title":"","lead":"","paragraphs":["",""]}},
 "sources":[{{"title":"","url":""}}]
}}
"""
    payload = {
        "model": os.environ.get("GROQ_RESEARCH_MODEL", "openai/gpt-oss-20b").strip(),
        "messages": [
            {"role": "system", "content": "Anda peneliti berita olahraga. Gunakan browser search; jangan pernah mengarang fakta atau URL. Kembalikan JSON yang diminta."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
        "max_completion_tokens": 3000,
        "tool_choice": "required",
        "tools": [{"type": "browser_search"}],
        "stream": False,
    }
    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}", "User-Agent": USER_AGENT},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=150) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:900]
        raise RuntimeError(f"Groq web research HTTP {exc.code}: {body}") from exc
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("Groq browser search tidak mengembalikan jawaban.")
    answer = str((choices[0].get("message") or {}).get("content") or "").strip()
    start, end = answer.find("{"), answer.rfind("}")
    if start < 0 or end <= start:
        raise RuntimeError("Jawaban riset Groq bukan JSON yang dapat dibaca.")
    result = json.loads(answer[start:end + 1])
    sources = []
    for item in result.get("sources") or []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if url.startswith("https://"):
            sources.append({"title": clean(item.get("title")), "url": url})
    return result, sources, ""


def gemini_grounded_report(match):
    if not GEMINI_API_KEY:
        raise RuntimeError("Secret GEMINI_API_KEY belum tersedia.")
    home = (match.get("homeTeam") or {}).get("name", "")
    away = (match.get("awayTeam") or {}).get("name", "")
    score = (match.get("score") or {}).get("fullTime") or {}
    competition = (match.get("competition") or {}).get("name", "kompetisi")
    prompt = f"""
Anda asisten riset editor sepak bola 7.SPORT. Gunakan Google Search untuk
memverifikasi pertandingan berikut. Utamakan laporan resmi klub/kompetisi
dan cocokkan dengan sedikitnya satu media olahraga independen yang kredibel.

Pertandingan: {home} vs {away}
Skor feed 7.SPORT: {score.get("home")}-{score.get("away")}
Kompetisi: {competition}
Tanggal UTC: {match.get("utcDate", "")}

Verifikasi skor, pencetak gol, menit gol, stadion, dan peristiwa penting. Untuk setiap gol, sertakan nama tim pencetak gol pada field team; menit tambahan ditulis seperti 45+2.
Jangan menebak, mengarang statistik/kutipan, atau menggunakan pengetahuan
sendiri bila fakta tidak ditemukan. Jika sumber resmi berbeda tentang menit gol,
kosongkan menit yang diperselisihkan dan jelaskan perbedaannya di verification_notes.
Buat artikel orisinal Bahasa Indonesia,
parafrase substansial, tanpa mengklaim 7.SPORT hadir di stadion.
Fakta tidak terverifikasi harus kosong dan dijelaskan di verification_notes.

Kembalikan JSON saja:
{{
 "match_facts": {{
  "home_team":"", "away_team":"", "score_home":0, "score_away":0,
  "venue":"", "goals":[{{"scorer":"","team":"","minute":0}}],
  "key_events":[], "verification_notes":""
 }},
 "article": {{"title":"","lead":"","paragraphs":["",""]}}
}}
"""
    endpoint = "https://generativelanguage.googleapis.com/v1beta/models/" + urllib.parse.quote(GEMINI_MODEL, safe="-_.") + ":generateContent"
    body = {
        "contents": [{"role":"user","parts":[{"text":prompt}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature":0.2,"maxOutputTokens":2200}
    }
    req = urllib.request.Request(endpoint, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type":"application/json","x-goog-api-key":GEMINI_API_KEY,"User-Agent":USER_AGENT}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=100) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:900]
        raise RuntimeError(f"Gemini API HTTP {exc.code}: {detail}") from exc
    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError("Gemini tidak mengembalikan kandidat jawaban.")
    candidate = candidates[0]
    answer = "".join(part.get("text","") for part in (candidate.get("content") or {}).get("parts",[]) if isinstance(part,dict)).strip()
    start, end = answer.find("{"), answer.rfind("}")
    if start < 0 or end <= start:
        raise RuntimeError("Jawaban Gemini bukan JSON yang dapat dibaca.")
    result = json.loads(answer[start:end+1])
    grounding = candidate.get("groundingMetadata") or {}
    sources, seen = [], set()
    for chunk in grounding.get("groundingChunks", []):
        web = chunk.get("web") or {}
        uri = str(web.get("uri") or "").strip()
        if uri.startswith("https://") and uri not in seen:
            seen.add(uri)
            sources.append({"title":clean(web.get("title")),"url":uri})
    search_html = str((grounding.get("searchEntryPoint") or {}).get("renderedContent") or "").strip()
    return result, sources, search_html

def _normal_team(value):
    value = clean(value).casefold()
    return re.sub(r"[^a-z0-9]+", "", value)


def verify_report(match, result, sources, detail=None):
    problems = []
    facts = result.get("match_facts") or {}
    article = result.get("article") or {}
    home = (match.get("homeTeam") or {}).get("name", "")
    away = (match.get("awayTeam") or {}).get("name", "")
    score = (match.get("score") or {}).get("fullTime") or {}
    if _normal_team(facts.get("home_team")) != _normal_team(home):
        problems.append("Nama tim tuan rumah tidak cocok dengan fixtures.json.")
    if _normal_team(facts.get("away_team")) != _normal_team(away):
        problems.append("Nama tim tamu tidak cocok dengan fixtures.json.")
    if facts.get("score_home") != score.get("home") or facts.get("score_away") != score.get("away"):
        problems.append("Skor riset tidak cocok dengan fixtures.json.")
    verification_notes = clean(facts.get("verification_notes")).casefold()
    if any(word in verification_notes for word in ("berbeda", "perbedaan", "discrepancy", "conflicting", "konflik")):
        problems.append("Ada perbedaan fakta antar sumber; perlu pemeriksaan editor sebelum artikel dibuat.")

    detail = detail or {}
    expected_venue = clean(detail.get("venue"))
    reported_venue = clean(facts.get("venue"))
    if expected_venue and reported_venue and _normal_team(expected_venue) != _normal_team(reported_venue):
        problems.append("Nama stadion berbeda dari data detail pertandingan.")
    if expected_venue and not reported_venue:
        problems.append("Stadion dari data detail belum dicantumkan dalam fakta.")

    expected_goals = detail.get("goals") or []
    reported_goals = facts.get("goals")
    if expected_goals:
        if not isinstance(reported_goals, list) or len(reported_goals) != len(expected_goals):
            problems.append("Jumlah pencetak gol tidak cocok dengan data detail pertandingan.")
        else:
            expected = sorted(
                (_normal_team((g.get("scorer") or {}).get("name")),
                 _normal_team((g.get("team") or {}).get("name")),
                 str(g.get("minute") if g.get("minute") is not None else "") + (("+" + str(g.get("injuryTime"))) if g.get("injuryTime") else ""))
                for g in expected_goals
            )
            reported = sorted(
                (_normal_team(g.get("scorer")), _normal_team(g.get("team")),
                 str(g.get("minute") if g.get("minute") is not None else ""))
                for g in reported_goals if isinstance(g, dict)
            )
            if reported != expected:
                problems.append("Nama tim, pencetak gol, atau menit gol tidak cocok dengan data detail.")
    elif isinstance(reported_goals, list):
        expected_count = int(score.get("home") or 0) + int(score.get("away") or 0)
        if len(reported_goals) != expected_count:
            problems.append("Jumlah pencetak gol tidak sama dengan jumlah gol pada skor akhir.")
        if any(not clean(g.get("scorer")) or not clean(g.get("team")) for g in reported_goals if isinstance(g, dict)):
            problems.append("Nama pencetak gol atau tim tidak lengkap.")
        if any(not isinstance(g, dict) for g in reported_goals):
            problems.append("Format daftar pencetak gol tidak valid.")

    official_domains = (
        "premierleague.com", "laliga.com", "legaseriea.it", " bundesliga.com",
        "ligue1.com", "uefa.com", "comofootball.com", "juventus.com",
    )
    independent_domains = (
        "bbc.co.uk", "reuters.com", "apnews.com", "espn.com", "skysports.com",
        "theguardian.com", "football-italia.net", "theathletic.com", "fourfourtwo.com", "foxsports.com", "footballwebpages.co.uk", "worldfootball.net",
    )
    domains = set()
    for item in sources:
        url = str(item.get("url") or "")
        host = urllib.parse.urlparse(url).netloc.lower().removeprefix("www.")
        if host:
            domains.add(host)
    official = any(any(d == allowed.strip() or d.endswith("." + allowed.strip()) for allowed in official_domains) for d in domains)
    independent = any(any(d == allowed or d.endswith("." + allowed) for allowed in independent_domains) for d in domains)
    if not official:
        problems.append("Belum ada referensi sumber resmi klub/kompetisi yang dikenali.")
    if not independent:
        problems.append("Belum ada referensi media olahraga independen yang dikenali.")

    if not clean(article.get("title")) or not clean(article.get("lead")):
        problems.append("Judul atau lead artikel kosong.")
    paragraphs = article.get("paragraphs")
    if not isinstance(paragraphs, list) or len([p for p in paragraphs if clean(p)]) < 2:
        problems.append("Artikel belum memiliki minimal dua paragraf berisi.")
    return problems

def verify_source_pages(match, sources):
    """Fetch cited pages and confirm each is reachable and contains both teams plus the final score."""
    home_obj = match.get("homeTeam") or {}
    away_obj = match.get("awayTeam") or {}
    home_keys = [home_obj.get("name", ""), home_obj.get("shortName", "")]
    away_keys = [away_obj.get("name", ""), away_obj.get("shortName", "")]
    score = (match.get("score") or {}).get("fullTime") or {}
    score_pattern = re.compile(
        rf"(?<!\d){int(score.get('home') or 0)}\s*[-–:]\s*{int(score.get('away') or 0)}(?!\d)"
    )
    checked = []
    for source in sources:
        item = dict(source)
        url = str(item.get("url") or "")
        host = urllib.parse.urlparse(url).netloc.lower().removeprefix("www.")
        item["page_checked"] = False
        if not url.startswith("https://") or not host:
            item["check_note"] = "URL bukan HTTPS yang valid."
            checked.append(item)
            continue
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
            with urllib.request.urlopen(req, timeout=20) as response:
                raw = response.read(1_500_000).decode("utf-8", errors="replace")
            page_text = clean(raw)
            normalized = _normal_team(page_text)
            home_ok = any(_normal_team(k) and (_normal_team(k) in normalized or _normal_team(k).replace("fc", "") in normalized) for k in home_keys)
            away_ok = any(_normal_team(k) and (_normal_team(k) in normalized or _normal_team(k).replace("fc", "") in normalized) for k in away_keys)
            score_ok = bool(score_pattern.search(page_text))
            item["page_checked"] = bool(home_ok and away_ok and score_ok)
            item["check_note"] = "Halaman dapat diakses dan memuat kedua tim serta skor." if item["page_checked"] else "Halaman terbuka tetapi nama tim/skor tidak cocok."
        except Exception as exc:
            item["check_note"] = "Halaman tidak dapat diverifikasi otomatis: " + clean(exc)[:180]
        checked.append(item)
    return checked


def find_commons_stadium_photo(match, detail):
    venue = clean(detail.get("venue"))
    if not venue:
        return None
    params = {"action":"query","format":"json","generator":"search",
        "gsrsearch":f'filetype:bitmap "{venue}"',"gsrnamespace":6,
        "gsrlimit":15,"prop":"imageinfo","iiprop":"url|extmetadata","iiurlwidth":1200}
    url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params)
    try:
        data = get_json(url, {"Accept":"application/json"})
    except Exception as exc:
        print("WARNING: Wikimedia Commons tidak dapat diakses:", exc)
        return None
    pages = (data.get("query") or {}).get("pages") or {}
    for page in pages.values():
        title = clean(page.get("title"))
        if _normal_team(venue) not in _normal_team(title):
            continue
        info_list = page.get("imageinfo") or []
        if not info_list:
            continue
        info = info_list[0]
        meta = info.get("extmetadata") or {}
        license_name = clean((meta.get("LicenseShortName") or {}).get("value"))
        license_lower = license_name.casefold()
        if not (license_lower.startswith("cc0") or license_lower.startswith("cc by ") or license_lower in {"public domain","pdm"}):
            continue
        if "noncommercial" in license_lower or "no derivatives" in license_lower:
            continue
        image_url = info.get("thumburl") or info.get("url") or ""
        page_url = info.get("descriptionurl") or ""
        if not image_url.startswith("https://") or not page_url.startswith("https://"):
            continue
        artist = clean((meta.get("Artist") or {}).get("value")) or "Kontributor Wikimedia Commons"
        return {"role":"illustrative_stadium_photo_not_match_action","image_url":image_url,
            "image_page_url":page_url,"photographer_or_credit":artist,"license":license_name,
            "license_url":clean((meta.get("LicenseUrl") or {}).get("value")),
            "source":"Wikimedia Commons",
            "usage_note":f"Foto stadion {venue}, bukan foto aksi pertandingan."}
    return None

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--match-id",type=int,default=DEFAULT_MATCH_ID)
    args = parser.parse_args()
    match = load_match(args.match_id)
    print("Match found:",(match.get("homeTeam") or {}).get("name"),(match.get("score") or {}).get("fullTime"),(match.get("awayTeam") or {}).get("name"))
    generation_error = ""
    provider_attempts = []
    selected_provider = ""
    article = {}
    problems = []
    detail = {}
    try:
        detail = fetch_match_detail(match)
    except Exception as exc:
        generation_error = "Data detail pertandingan tidak tersedia: " + clean(exc)[:700]
        problems.append("Data detail pertandingan dari football-data.org gagal diambil; draft ditahan.")

    if detail:
        try:
            try:
                report, sources, search_html = gemini_grounded_report(match)
                research_provider = "Gemini"
            except Exception as gemini_exc:
                print("Gemini research unavailable; trying Groq browser search:", clean(gemini_exc)[:300])
                report, sources, search_html = groq_grounded_report(match, detail)
                research_provider = "Groq Browser Search"
            sources = verify_source_pages(match, sources)
            problems.extend(verify_report(match, report, sources, detail))
            checked_domains = {
                urllib.parse.urlparse(str(x.get("url") or "")).netloc.lower().removeprefix("www.")
                for x in sources if x.get("page_checked")
            }
            official_ok = any(any(d == x or d.endswith("." + x) for x in ("comofootball.com", "juventus.com", "legaseriea.it", "seriea.com", "premierleague.com", "laliga.com", "bundesliga.com", "ligue1.com", "uefa.com")) for d in checked_domains)
            independent_ok = any(any(d == x or d.endswith("." + x) for x in ("bbc.co.uk", "reuters.com", "apnews.com", "espn.com", "skysports.com", "theguardian.com", "football-italia.net", "theathletic.com", "fourfourtwo.com", "foxsports.com", "footballwebpages.co.uk", "worldfootball.net")) for d in checked_domains)
            if not official_ok:
                problems.append("Belum ada halaman sumber resmi yang lolos pemeriksaan URL, tim, dan skor.")
            if not independent_ok:
                problems.append("Belum ada halaman media independen yang lolos pemeriksaan URL, tim, dan skor.")
            if not problems:
                article, selected_provider, provider_attempts = generate_with_fallback(
                    match,
                    report.get("match_facts") or {},
                    sources,
                    report.get("article") or {},
                )
                if not clean(article.get("title")) or not clean(article.get("lead")):
                    problems.append("Judul atau lead artikel kosong.")
                if not isinstance(article.get("paragraphs"), list) or len([p for p in article.get("paragraphs", []) if clean(p)]) < 2:
                    problems.append("Artikel belum memiliki minimal dua paragraf.")
                if not problems:
                    selected_provider = selected_provider or research_provider
        except Exception as exc:
            generation_error = clean(exc)[:1600]
            if not problems:
                problems = ["Riset fakta atau penulisan AI belum berhasil; draft ditahan untuk pemeriksaan ulang."]
            provider_attempts = locals().get("provider_attempts", [])
    else:
        report, sources, search_html = {}, [], ""
    photo = find_commons_stadium_photo(match, detail)
    output = {
        "generated_at":datetime.now(timezone.utc).isoformat(),"match_id":args.match_id,"match":match,"match_detail":detail,
        "editorial_status":"held_for_review" if problems else "draft_ready_for_human_review",
        "hold_reasons":problems,"generation_error":generation_error,
        "verified_facts":report.get("match_facts") or {},
        "editorial_content":article,"selected_ai_provider":selected_provider,"research_provider":locals().get("research_provider", ""),
        "ai_provider_attempts":provider_attempts,"sources":sources,"photo":photo,
        "google_search_suggestion_html":search_html,
        "publication_note":"PROTOTYPE ONLY. Tidak diterbitkan ke news.json atau situs publik."
    }
    OUTPUT.write_text(json.dumps(output,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("Draft saved:",OUTPUT)
    print("Status:",output["editorial_status"])
    for reason in problems: print("HOLD:",reason)
    print("Grounded sources:",len(sources))
    print("Licensed stadium photo:","found" if photo else "not found; no image will be used")
    return 0

if __name__ == "__main__":
    try: raise SystemExit(main())
    except Exception as exc:
        print("ERROR:",exc,file=sys.stderr)
        raise SystemExit(1)
