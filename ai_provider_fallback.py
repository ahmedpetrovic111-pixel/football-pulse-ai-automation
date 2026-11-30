"""Provider fallback for isolated 7.SPORT match-article drafts.

This module only generates article prose from an already verified evidence pack.
It never researches facts, invents sources, or publishes to news.json.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any

USER_AGENT = "7SPORT-match-article-prototype/1.0"


def _extract_json(text: str) -> dict[str, Any]:
    text = (text or "").strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("Respons AI bukan JSON.")
    value = json.loads(text[start:end + 1])
    if not isinstance(value, dict):
        raise ValueError("JSON AI bukan objek.")
    article = value.get("article", value)
    if not isinstance(article, dict):
        raise ValueError("Bagian artikel tidak valid.")
    title = str(article.get("title") or "").strip()
    lead = str(article.get("lead") or "").strip()
    paragraphs = article.get("paragraphs")
    if not title or not lead or not isinstance(paragraphs, list) or len(paragraphs) < 2:
        raise ValueError("Judul, lead, atau minimal dua paragraf tidak tersedia.")
    paragraphs = [str(p).strip() for p in paragraphs if str(p).strip()]
    if len(paragraphs) < 2:
        raise ValueError("Artikel harus memiliki minimal dua paragraf berisi.")
    return {"title": title, "lead": lead, "paragraphs": paragraphs}


def _request_json(url: str, payload: dict, headers: dict[str, str], timeout: int = 75) -> tuple[dict, dict]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT, **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8")), dict(response.headers.items())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:700]
        raise RuntimeError(f"HTTP {exc.code}: {body}") from exc


def _article_prompt(match: dict, facts: dict, sources: list[dict]) -> str:
    home = (match.get("homeTeam") or {}).get("name", "")
    away = (match.get("awayTeam") or {}).get("name", "")
    score = (match.get("score") or {}).get("fullTime") or {}
    evidence = {
        "fixture": {
            "home": home, "away": away,
            "score": f'{score.get("home")}-{score.get("away")}',
            "competition": (match.get("competition") or {}).get("name"),
            "utcDate": match.get("utcDate"),
        },
        "verified_facts": facts,
        "source_references": sources,
    }
    return (
        "Anda penulis berita sepak bola 7.SPORT. Tulis artikel Bahasa Indonesia yang orisinal, "
        "profesional, ringkas tetapi informatif, berdasarkan PAKET FAKTA di bawah. "
        "Paket fakta sudah diperiksa terhadap feed pertandingan dan sumber resmi serta independen. "
        "Jangan menambah fakta, statistik, kutipan, suasana stadion, atau detail yang tidak ada. "
        "Jangan mengubah skor, nama pemain, atau menit gol. Jika suatu fakta kosong/tidak pasti, "
        "jangan menyebutkannya. Jangan mengaku hadir di stadion. Hindari kalimat promosi dan "
        "jangan menyalin kalimat sumber. Kembalikan JSON saja dengan bentuk "
        '{"title":"...","lead":"...","paragraphs":["...","..."]}.\n\nPAKET FAKTA:\n'
        + json.dumps(evidence, ensure_ascii=False)
    )


def _openai_compatible(provider: str, key: str, model: str, prompt: str) -> dict:
    if provider == "groq":
        url = "https://api.groq.com/openai/v1/chat/completions"
        extra = {}
    else:
        url = "https://openrouter.ai/api/v1/chat/completions"
        extra = {"HTTP-Referer": "https://petrovic111-football-pulse-ai.static.hf.space",
                 "X-Title": "7.SPORT"}
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Ikuti instruksi editorial 7.SPORT. Jangan mengarang fakta."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
        "max_tokens": 1800,
    }
    data, _ = _request_json(url, payload, {"Authorization": f"Bearer {key}", **extra})
    choices = data.get("choices") or []
    if not choices:
        raise ValueError("Provider tidak mengembalikan pilihan jawaban.")
    return _extract_json((choices[0].get("message") or {}).get("content") or "")


def _claude(key: str, model: str, prompt: str) -> dict:
    payload = {
        "model": model,
        "max_tokens": 1800,
        "temperature": 0.2,
        "system": "Anda penulis berita sepak bola 7.SPORT. Jangan mengarang fakta.",
        "messages": [{"role": "user", "content": prompt}],
    }
    data, _ = _request_json(
        "https://api.anthropic.com/v1/messages", payload,
        {"x-api-key": key, "anthropic-version": "2023-06-01"},
    )
    parts = data.get("content") or []
    answer = "\n".join(str(p.get("text") or "") for p in parts if p.get("type") == "text")
    return _extract_json(answer)


def _cooldown_hint(error: str) -> int | None:
    match = re.search(r"(?:retry-after|retry after)[^0-9]{0,12}(\d+)", error, re.I)
    if match:
        return max(60, min(int(match.group(1)), 86400))
    if re.search(r"HTTP 429|rate.?limit|quota|resource.?exhausted", error, re.I):
        return 3600
    return None


def generate_with_fallback(
    match: dict,
    verified_facts: dict,
    sources: list[dict],
    gemini_draft: dict | None = None,
) -> tuple[dict, str, list[dict]]:
    """Try Groq -> already-grounded Gemini draft -> OpenRouter free -> optional Claude.

    Claude is deliberately disabled unless ALLOW_CLAUDE_API=true because its API is
    not a permanently free tier. OpenRouter is restricted to a :free model by default.
    """
    prompt = _article_prompt(match, verified_facts, sources)
    attempts: list[dict] = []

    providers = [
        ("Groq", os.getenv("GROQ_API_KEY", "").strip(),
         os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip(), "groq"),
    ]
    for name, key, model, kind in providers:
        if not key:
            attempts.append({"provider": name, "status": "skipped", "reason": "API key belum dipasang."})
            continue
        try:
            article = _openai_compatible(kind, key, model, prompt)
            attempts.append({"provider": name, "status": "success", "model": model})
            return article, name, attempts
        except Exception as exc:
            message = str(exc)[:700]
            attempts.append({"provider": name, "status": "failed", "error": message,
                             "cooldown_seconds": _cooldown_hint(message)})

    if gemini_draft:
        try:
            article = _extract_json(json.dumps(gemini_draft, ensure_ascii=False))
            attempts.append({"provider": "Gemini", "status": "success",
                             "note": "Menggunakan naskah dari proses riset Gemini yang sama; tidak mengirim permintaan kedua."})
            return article, "Gemini", attempts
        except Exception as exc:
            attempts.append({"provider": "Gemini", "status": "failed", "error": str(exc)[:500]})
    else:
        attempts.append({"provider": "Gemini", "status": "skipped",
                         "reason": "Tidak ada draft Gemini yang dapat digunakan dari proses riset."})

    openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    openrouter_model = os.getenv("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free").strip()
    if openrouter_key:
        if not openrouter_model.endswith(":free"):
            attempts.append({"provider": "OpenRouter", "status": "blocked",
                             "reason": "Model harus berakhiran :free; mode berbayar tidak diizinkan."})
        else:
            try:
                article = _openai_compatible("openrouter", openrouter_key, openrouter_model, prompt)
                attempts.append({"provider": "OpenRouter", "status": "success", "model": openrouter_model})
                return article, "OpenRouter", attempts
            except Exception as exc:
                message = str(exc)[:700]
                attempts.append({"provider": "OpenRouter", "status": "failed", "error": message,
                                 "cooldown_seconds": _cooldown_hint(message)})
    else:
        attempts.append({"provider": "OpenRouter", "status": "skipped", "reason": "API key belum dipasang."})

    claude_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if os.getenv("ALLOW_CLAUDE_API", "").lower() == "true" and claude_key:
        model = os.getenv("CLAUDE_MODEL", "claude-3-5-haiku-latest").strip()
        try:
            article = _claude(claude_key, model, prompt)
            attempts.append({"provider": "Claude", "status": "success", "model": model,
                             "note": "API Claude dapat menimbulkan biaya; hanya aktif karena diizinkan eksplisit."})
            return article, "Claude", attempts
        except Exception as exc:
            message = str(exc)[:700]
            attempts.append({"provider": "Claude", "status": "failed", "error": message,
                             "cooldown_seconds": _cooldown_hint(message)})
    else:
        attempts.append({"provider": "Claude", "status": "disabled",
                         "reason": "API Claude berpotensi berbayar; perlu izin eksplisit ALLOW_CLAUDE_API=true."})

    raise RuntimeError("Semua jalur penulisan AI yang diizinkan gagal atau belum dikonfigurasi: "
                       + json.dumps(attempts, ensure_ascii=False))
