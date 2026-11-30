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

Verifikasi skor, pencetak gol, menit gol, stadion, dan peristiwa penting.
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
  "venue":"", "goals":[{{"scorer":"","minute":""}}],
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

def verify_report(match, result, sources):
    problems = []
    facts = result.get("match_facts") or {}
    article = result.get("article") or {}
    home = (match.get("homeTeam") or {}).get("name","").casefold()
    away = (match.get("awayTeam") or {}).get("name","").casefold()
    score = (match.get("score") or {}).get("fullTime") or {}
    if clean(facts.get("home_team")).casefold() not in {home,"como","como 1907"}:
        problems.append("Nama tim tuan rumah tidak cocok.")
    if clean(facts.get("away_team")).casefold() not in {away,"juventus","juventus fc"}:
        problems.append("Nama tim tamu tidak cocok.")
    if facts.get("score_home") != score.get("home") or facts.get("score_away") != score.get("away"):
        problems.append("Skor Gemini tidak cocok dengan fixtures.json.")
    if "sinigaglia" not in clean(facts.get("venue")).casefold():
        problems.append("Stadion belum terverifikasi.")
    goals = facts.get("goals")
    if not isinstance(goals,list) or len(goals) != 3:
        problems.append("Daftar tiga pencetak gol belum lengkap.")
    else:
        names = " ".join(clean(g.get("scorer")).casefold() for g in goals if isinstance(g,dict))
        if "paz" not in names or "douvikas" not in names:
            problems.append("Nico Paz dan/atau Douvikas tidak ada pada daftar pencetak gol.")
    official_domains = ("comofootball.com","juventus.com","legaseriea.it")
    independent_domains = ("bbc.co.uk","reuters.com","apnews.com","espn.com","skysports.com","theguardian.com","sofascore.com","football-italia.net","blackwhitereadallover.com")
    domains = {urllib.parse.urlparse(x["url"]).netloc.lower().removeprefix("www.") for x in sources}
    official = any(any(d == allowed or d.endswith("."+allowed) for allowed in official_domains) for d in domains)
    independent = any(any(d == allowed or d.endswith("."+allowed) for allowed in independent_domains) for d in domains)
    if not official:
        problems.append("Sumber resmi klub/kompetisi belum ditemukan di referensi Gemini.")
    if not independent:
        problems.append("Sumber media independen belum ditemukan di referensi Gemini.")
    return problems

def find_commons_stadium_photo():
    params = {"action":"query","format":"json","generator":"search",
        "gsrsearch":'filetype:bitmap "Stadio Sinigaglia Distinti 2025"',"gsrnamespace":6,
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
        if "sinigaglia" not in title.casefold():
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
            "usage_note":"Foto stadion ilustratif, bukan foto aksi pertandingan Como-Juventus."}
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
    try:
        report, sources, search_html = gemini_grounded_report(match)
        problems = verify_report(match,report,sources)
        if not problems:
            article, selected_provider, provider_attempts = generate_with_fallback(
                match,
                report.get("match_facts") or {},
                sources,
                report.get("article") or {},
            )
            if not clean(article.get("title")) or not clean(article.get("lead")):
                problems.append("Judul atau lead artikel kosong.")
            if not isinstance(article.get("paragraphs"),list) or len(article.get("paragraphs",[])) < 2:
                problems.append("Artikel belum memiliki minimal dua paragraf.")
    except Exception as exc:
        report, sources, search_html = locals().get("report", {}), locals().get("sources", []), locals().get("search_html", "")
        generation_error = clean(exc)[:1600]
        if not problems if "problems" in locals() else True:
            problems = ["Riset fakta atau penulisan AI belum berhasil; draft ditahan untuk pemeriksaan ulang."]
        provider_attempts = locals().get("provider_attempts", [])
    photo = find_commons_stadium_photo()
    if not photo:
        problems.append("Foto stadion Sinigaglia berlisensi CC0/CC BY/Public Domain belum ditemukan; tanpa foto.")
    output = {
        "generated_at":datetime.now(timezone.utc).isoformat(),"match_id":args.match_id,"match":match,
        "editorial_status":"held_for_review" if problems else "draft_ready_for_human_review",
        "hold_reasons":problems,"generation_error":generation_error,
        "verified_facts":report.get("match_facts") or {},
        "editorial_content":article,"selected_ai_provider":selected_provider,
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
