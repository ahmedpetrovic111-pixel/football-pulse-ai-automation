#!/usr/bin/env python3
"""Isolated 7.SPORT community-first match research prototype.

Reads the existing fixtures.json, asks Gemini Google Search grounding to research
recent completed matches using public fan/community material first, cross-checks
the final score against the fixture feed, and creates private article drafts.
It never writes news.json and never publishes to the website.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

FIXTURES = Path("fixtures.json")
OUTPUT = Path("community_match_drafts.json")
MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GROQ_KEY = os.getenv("GROQ_API_KEY", "").strip()
USER_AGENT = "7SPORT-community-match-research/0.2"
WINDOW_DAYS = 7

# club2 list copied from the user's 7.SPORT Space screenshot.
PRIORITY_CLUBS = {
    "PL": ["Arsenal", "Manchester City", "Liverpool", "Manchester United", "Chelsea", "Tottenham"],
    "PD": ["Real Madrid", "Barcelona", "Atletico Madrid", "Real Betis"],
    "SA": ["AC Milan", "Inter Milan", "Juventus", "Roma", "Como"],
    "BL1": ["Bayern Munich", "Borussia Dortmund", "Bayer Leverkusen", "RB Leipzig"],
    "FL1": ["Paris Saint-Germain", "Marseille", "Lyon"],
    "CL": ["Arsenal", "Manchester City", "Liverpool", "Manchester United", "Chelsea",
           "Tottenham", "Real Madrid", "Barcelona", "Atletico Madrid", "Real Betis",
           "AC Milan", "Inter Milan", "Juventus", "Roma", "Como", "Bayern Munich",
           "Borussia Dortmund", "Bayer Leverkusen", "RB Leipzig", "Paris Saint-Germain",
           "Marseille", "Lyon"],
}
COMPETITIONS = {"PL", "PD", "SA", "BL1", "FL1", "CL"}
MAJOR_MEDIA = (
    "espn.", "bbc.", "sky.com", "skysports.", "goal.com", "reuters.",
    "apnews.", "theguardian.", "independent.", "foxsports.", "si.com",
    "sports.yahoo.", "90min.", "talksport.", "sportbible."
)

def clean(s: object) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()

def get_recent_matches() -> list[dict]:
    if not FIXTURES.exists():
        raise RuntimeError("fixtures.json tidak ditemukan.")
    data = json.loads(FIXTURES.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=WINDOW_DAYS)
    result = []
    for m in data.get("matches", []):
        comp = (m.get("competition") or {}).get("code")
        if comp not in COMPETITIONS or m.get("status") not in {"FINISHED", "AWARDED"}:
            continue
        try:
            played = datetime.fromisoformat(str(m.get("utcDate", "")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if not (cutoff <= played <= now):
            continue
        score = (m.get("score") or {}).get("fullTime") or {}
        if score.get("home") is None or score.get("away") is None:
            continue
        home = (m.get("homeTeam") or {}).get("name", "")
        away = (m.get("awayTeam") or {}).get("name", "")
        clubs = PRIORITY_CLUBS.get(comp, [])
        normalized = (home + " " + away).casefold()
        priority = any(c.casefold() in normalized for c in clubs)
        result.append({
            "id": m.get("id"), "competition_code": comp,
            "competition": (m.get("competition") or {}).get("name", comp),
            "utcDate": m.get("utcDate"), "home": home, "away": away,
            "score_home": score["home"], "score_away": score["away"],
            "priority_club2": priority,
        })
    return sorted(result, key=lambda x: (not x["priority_club2"], x["utcDate"]))

def gemini_research(matches: list[dict]) -> tuple[dict, list[dict]]:
    if not API_KEY:
        raise RuntimeError("Secret GEMINI_API_KEY belum tersedia.")
    prompt = f"""
Anda adalah peneliti fakta pertandingan untuk redaksi 7.SPORT.
Cari pertandingan yang telah selesai dalam TUJUH HARI TERAKHIR pada enam kompetisi: Premier League (PL), LaLiga (PD), Serie A (SA), Bundesliga (BL1), Ligue 1 (FL1), dan UEFA Champions League (CL). Jangan membatasi pencarian hanya pada daftar fixture. Jika daftar fixture kosong atau tidak lengkap, tetap lakukan pencarian mandiri berdasarkan tanggal dan kompetisi. Daftar fixture di bawah hanyalah petunjuk/baseline opsional untuk pemeriksaan silang.

KEBIJAKAN SUMBER:
- Prioritaskan konten komunitas penggemar yang terbuka untuk publik: posting publik
  X, Instagram, Threads, Facebook, Reddit, YouTube (deskripsi/postingan publik),
  forum suporter, blog komunitas, dan situs komunitas klub.
- Jangan gunakan media olahraga besar/penerbit berita besar sebagai sumber bukti
  utama. Jangan jadikan artikel media besar sebagai pengganti sumber komunitas.
- Jangan menyalin tulisan, caption, foto, video, atau desain komunitas. Ambil fakta
  dasar saja dan rangkum dengan kata-kata sendiri.
- Hanya gunakan materi yang dapat diakses publik tanpa login atau melewati batas akses.
- Google Search mungkin tidak dapat mengindeks semua unggahan, komentar, atau konten
  platform. Jangan mengaku telah memeriksa platform/komentar yang tidak benar-benar
  muncul dalam hasil penelusuran.
- Untuk pencetak gol, menit gol dan stadion, cari konfirmasi dari setidaknya dua
  unggahan/laporan komunitas yang tampak berasal dari akun/penerbit berbeda.
  Jika tidak ada dua bukti komunitas yang cukup, isi null dan beri status hold.
- Jangan mengarang. Jika sumber komunitas saling menyalin, anggap satu asal informasi.
- Jika fixture baseline tersedia, skor akhir wajib sama dengan baseline; jika berbeda, tandai conflict.
- Jika fixture baseline tidak tersedia, skor hanya boleh berstatus community_confirmed bila dua sumber komunitas independen mendukung skor yang sama; selain itu unknown/hold.
- Simpan URL/domain bukti hanya untuk audit internal; URL tidak perlu dimasukkan
  ke naskah artikel yang akan dibaca publik.

Keluarkan JSON valid saja:
{{
 "matches":[
  {{
   "fixture_id":null,
   "competition_code":"PL", "competition":"", "match_date":"YYYY-MM-DD",
   "home":"", "away":"", "score_home":0, "score_away":0,
   "scorers":[{{"name":"","minute":""}}],
   "stadium":null,
   "community_evidence_count":0,
   "community_platforms":[],
   "evidence":[{{"platform":"","account_or_community":"","domain":"","url":"","what_it_supports":""}}],
   "score_check":"match|community_confirmed|conflict|unknown",
   "fact_status":"ready|hold",
   "hold_reason":""
  }}
 ]
}}
Fixture baseline:
{json.dumps(matches, ensure_ascii=False)}
"""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(MODEL, safe='-_.')}:generateContent"
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 7000},
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": API_KEY,
                 "User-Agent": USER_AGENT}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=180) as res:
            response = json.loads(res.read().decode())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Gemini API HTTP {exc.code}: {exc.read().decode(errors='replace')[:800]}") from exc
    candidates = response.get("candidates") or []
    if not candidates:
        raise RuntimeError("Gemini tidak mengembalikan hasil.")
    candidate = candidates[0]
    text = "".join(p.get("text", "") for p in (candidate.get("content") or {}).get("parts", []))
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise RuntimeError("Respons Gemini bukan JSON.")
    data = json.loads(text[start:end+1])
    chunks = (candidate.get("groundingMetadata") or {}).get("groundingChunks") or []
    grounding = []
    for c in chunks:
        w = c.get("web") or {}
        if w.get("uri"):
            grounding.append({"title": clean(w.get("title")), "url": w["uri"]})
    return data, grounding

def validate(matches: list[dict], research: dict) -> list[dict]:
    baseline = {str(m["id"]): m for m in matches if m.get("id") is not None}
    by_teams = {(m["home"].casefold(), m["away"].casefold()): m for m in matches}
    output = []
    seen = set()
    for item in research.get("matches", []):
        if not isinstance(item, dict):
            continue
        home, away = clean(item.get("home")), clean(item.get("away"))
        if not home or not away:
            continue
        try:
            fid = str(int(item.get("fixture_id")))
        except (TypeError, ValueError):
            fid = ""
        base = baseline.get(fid) if fid else None
        base = base or by_teams.get((home.casefold(), away.casefold()))
        problems = []
        if base:
            if home.casefold() != base["home"].casefold() or away.casefold() != base["away"].casefold():
                problems.append("Nama klub tidak cocok dengan fixture.")
            if item.get("score_home") != base["score_home"] or item.get("score_away") != base["score_away"]:
                problems.append("Skor Gemini berbeda dari baseline fixtures.")
            if item.get("score_check") != "match":
                problems.append("Gemini belum memastikan kecocokan dengan fixture.")
            item["baseline_fixture"] = base
            item["priority_club2"] = base["priority_club2"]
        else:
            if item.get("score_check") != "community_confirmed":
                problems.append("Tidak ada fixture pembanding dan skor belum dikonfirmasi komunitas.")
            comp = clean(item.get("competition_code")).upper()
            clubs = PRIORITY_CLUBS.get(comp, [])
            joined = (home + " " + away).casefold()
            item["priority_club2"] = any(c.casefold() in joined for c in clubs)
            if comp not in COMPETITIONS:
                problems.append("Kompetisi tidak termasuk enam kompetisi sasaran.")
        if item.get("score_check") == "conflict":
            problems.append("Ada konflik skor.")
        if int(item.get("community_evidence_count") or 0) < 2:
            problems.append("Kurang dari dua bukti komunitas.")
        evidence = item.get("evidence") if isinstance(item.get("evidence"), list) else []
        usable = []
        for ev in evidence:
            if not isinstance(ev, dict):
                continue
            domain = clean(ev.get("domain")).lower()
            url = clean(ev.get("url"))
            if not domain or any(x in domain for x in MAJOR_MEDIA):
                continue
            if url.startswith("https://"):
                usable.append(ev)
        unique_domains = {clean(e.get("domain")).lower().removeprefix("www.") for e in usable}
        if len(unique_domains) < 2:
            problems.append("Belum ada dua domain komunitas berbeda yang dapat diaudit.")
        if item.get("fact_status") != "ready":
            problems.append(clean(item.get("hold_reason")) or "Gemini menandai fakta belum siap.")
        item["audit_evidence"] = usable
        item["editorial_status"] = "ready_for_groq_draft" if not problems else "held_for_review"
        item["hold_reasons"] = problems
        key = "|".join([clean(item.get("competition_code")).upper(), home.casefold(), away.casefold(), clean(item.get("match_date"))])
        if key in seen:
            continue
        seen.add(key)
        output.append(item)
    return sorted(output, key=lambda x: (not x.get("priority_club2", False), clean(x.get("match_date"))))

def groq_draft(match: dict) -> dict:
    if not GROQ_KEY:
        return {"status": "skipped", "reason": "GROQ_API_KEY belum dipasang."}
    # Evidence URLs are deliberately excluded from Groq's article-writing input.
    facts = {
        "competition": match.get("competition", ""),
        "home": match.get("home", ""), "away": match.get("away", ""),
        "score": f'{match.get("score_home")}-{match.get("score_away")}',
        "scorers": match.get("scorers") or [], "stadium": match.get("stadium"),
    }
    prompt = ("Tulis berita sepak bola Bahasa Indonesia yang orisinal berdasarkan fakta JSON ini. "
      "Jangan menambahkan statistik, kutipan, jalannya pertandingan, atau fakta lain yang tidak tersedia. "
      "Jika pencetak gol/stadion kosong, jangan menebak. Kembalikan JSON saja: "
      '{"title":"...","lead":"...","paragraphs":["...","..."]}.\n' + json.dumps(facts, ensure_ascii=False))
    req = urllib.request.Request("https://api.groq.com/openai/v1/chat/completions",
      data=json.dumps({"model": os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
        "messages":[{"role":"system","content":"Anda penulis berita 7.SPORT. Dilarang mengarang."},
                    {"role":"user","content":prompt}],
        "temperature":0.2,"max_tokens":1200}).encode(),
      headers={"Content-Type":"application/json","Authorization":f"Bearer {GROQ_KEY}"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=90) as res:
            data = json.loads(res.read().decode())
        content = data["choices"][0]["message"]["content"]
        start, end = content.find("{"), content.rfind("}")
        draft = json.loads(content[start:end+1])
        return {"status":"draft_created","article":draft}
    except Exception as exc:
        return {"status":"failed","reason":clean(exc)[:500]}

def main() -> int:
    matches = get_recent_matches()
    print(f"Fixture selesai dalam {WINDOW_DAYS} hari: {len(matches)}")
    # Gemini tetap berjalan meskipun fixture kosong; fixture hanya baseline opsional.
    research, grounding = gemini_research(matches)
    checked = validate(matches, research)
    for item in checked:
        if item["editorial_status"] == "ready_for_groq_draft":
            item["groq"] = groq_draft(item)
        else:
            item["groq"] = {"status":"blocked","reason":"Fakta ditahan sebelum Groq."}
    payload = {"generated_at":datetime.now(timezone.utc).isoformat(),
      "window_days":WINDOW_DAYS,"source_policy":"public fan/community content first; major sports media excluded",
      "fixtures_considered":matches,"research_results":checked,
      "grounding_audit":grounding,
      "publication":"NOT PUBLISHED. Prototype artifact only; does not write news.json."}
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    ready = sum(x["editorial_status"] == "ready_for_groq_draft" for x in checked)
    print(f"Riset: {len(checked)}; lolos ke Groq: {ready}; ditahan: {len(checked)-ready}")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print("ERROR:", clean(exc), file=sys.stderr)
        raise SystemExit(1)
