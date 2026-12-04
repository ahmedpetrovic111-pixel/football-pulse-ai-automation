#!/usr/bin/env python3
"""Manual-only 7.SPORT Groq drafting test from independently checked match facts.
Never scrapes Instagram, never sends source URLs to Groq, never publishes news.json.
"""
from __future__ import annotations
import json, os, re, sys, urllib.error, urllib.request
from datetime import datetime, timezone
from pathlib import Path

OUTPUT = Path("community_match_groq_drafts.json")
API_KEY = os.getenv("GROQ_API_KEY", "").strip()
MODEL = os.getenv("GROQ_MODEL", "").strip() or "llama-3.3-70b-versatile"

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
]

def clean(value):
    return re.sub(r"\\s+", " ", str(value or "")).strip()

def draft_one(match):
    facts = {
        "date": match["date"], "competition": match["competition"],
        "home_team": match["home"], "away_team": match["away"],
        "final_score": match["score"], "goals": match["goals"],
    }
    prompt = (
        "Tulis satu draf berita sepak bola orisinal berbahasa Indonesia untuk 7.SPORT "
        "berdasarkan FAKTA JSON berikut saja. Jangan mencari atau menambahkan fakta "
        "dari ingatan. Jangan menambahkan statistik, kutipan, kondisi klasemen, "
        "jalannya pertandingan, motif, atau reaksi yang tidak tercantum. "
        "Gunakan nama dan menit pencetak gol persis seperti data. "
        "Buat judul informatif, lead ringkas, dan 2-3 paragraf. "
        "Hindari bahasa sensasional dan jangan mengklaim reporter 7.SPORT hadir di stadion. "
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
    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {API_KEY}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as response:
            data = json.loads(response.read().decode("utf-8"))
        content = data["choices"][0]["message"]["content"]
        start, end = content.find("{"), content.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("Respons Groq bukan JSON.")
        article = json.loads(content[start:end + 1])
        if not clean(article.get("title")) or not clean(article.get("lead")):
            raise ValueError("Judul atau lead kosong.")
        if not isinstance(article.get("paragraphs"), list) or len(article["paragraphs"]) < 2:
            raise ValueError("Paragraf artikel kurang dari dua.")
        return {"status": "draft_created", "article": article}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:700]
        return {"status": "failed", "reason": f"Groq HTTP {exc.code}: {detail}"}
    except Exception as exc:
        return {"status": "failed", "reason": clean(exc)[:700]}

def main():
    if not API_KEY:
        raise RuntimeError("Secret GROQ_API_KEY belum tersedia; jangan tempelkan key ke log atau chat.")
    results = []
    for match in MATCHES:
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
        "matches": results,
        "publication": "PRIVATE DRAFT ONLY. No publication; news.json untouched.",
        "source_policy": "Only checked match facts are sent to Groq; source URLs are retained privately and not sent to Groq.",
    }
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Draf berhasil: {payload['draft_count']}/{len(results)}")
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
