"""Groq-only article writer for isolated 7.SPORT match-article drafts.

This module only generates article prose from an evidence pack researched by Gemini
and checked against the fixture/detail feed. It never performs web research,
uses another AI provider, or publishes to news.json.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any

USER_AGENT = "7SPORT-match-article-prototype/1.0"


def _extract_json(text: str) -> dict[str, Any]:
    text = (text or "").strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("Respons Groq bukan JSON.")
    value = json.loads(text[start:end + 1])
    if not isinstance(value, dict):
        raise ValueError("JSON Groq bukan objek.")
    article = value.get("article", value)
    if not isinstance(article, dict):
        raise ValueError("Bagian artikel tidak valid.")
    title = str(article.get("title") or "").strip()
    lead = str(article.get("lead") or "").strip()
    paragraphs = article.get("paragraphs")
    if not title or not lead or not isinstance(paragraphs, list):
        raise ValueError("Judul, lead, atau paragraf artikel tidak tersedia.")
    paragraphs = [str(p).strip() for p in paragraphs if str(p).strip()]
    if len(paragraphs) < 2:
        raise ValueError("Artikel harus memiliki minimal dua paragraf berisi.")
    return {"title": title, "lead": lead, "paragraphs": paragraphs}


def _request_json(url: str, payload: dict, headers: dict[str, str], timeout: int = 75) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT, **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:700]
        raise RuntimeError(f"Groq HTTP {exc.code}: {body}") from exc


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
        "profesional, ringkas tetapi informatif, hanya berdasarkan PAKET FAKTA di bawah. "
        "Paket fakta dikumpulkan oleh Gemini melalui Google Search dan diperiksa terhadap "
        "data pertandingan serta sumber resmi dan independen. Jangan melakukan riset tambahan "
        "atau menambahkan fakta, statistik, kutipan, suasana stadion, atau detail yang tidak ada. "
        "Jangan mengubah skor, nama pemain, atau menit gol. Jika suatu fakta kosong/tidak pasti, "
        "jangan menyebutkannya. Jangan mengaku hadir di stadion. Hindari kalimat promosi dan "
        "jangan menyalin kalimat sumber. Tulis judul, lead, dan minimal 3 paragraf bermakna. "
        "Kembalikan JSON saja dengan bentuk "
        '{"title":"...","lead":"...","paragraphs":["...","...","..."]}.\n\nPAKET FAKTA:\n'
        + json.dumps(evidence, ensure_ascii=False)
    )


def _cooldown_hint(error: str) -> int | None:
    match = re.search(r"(?:retry-after|retry after)[^0-9]{0,12}(\d+)", error, re.I)
    if match:
        return max(60, min(int(match.group(1)), 86400))
    if re.search(r"HTTP 429|rate.?limit|quota|resource.?exhausted", error, re.I):
        return 3600
    return None


def generate_with_groq(
    match: dict,
    verified_facts: dict,
    sources: list[dict],
) -> tuple[dict, str, list[dict]]:
    """Generate prose with Groq only; on failure, raise so the caller holds the draft."""
    key = os.getenv("GROQ_API_KEY", "").strip()
    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b").strip()
    if not key:
        raise RuntimeError("Secret GROQ_API_KEY belum tersedia.")
    prompt = _article_prompt(match, verified_facts, sources)
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Ikuti instruksi editorial 7.SPORT. Jangan mengarang fakta atau melakukan riset web."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
        "max_completion_tokens": 1800,
        "reasoning_effort": "low",
    }
    try:
        data = _request_json(
            "https://api.groq.com/openai/v1/chat/completions",
            payload,
            {"Authorization": f"Bearer {key}"},
        )
        choices = data.get("choices") or []
        if not choices:
            raise ValueError("Groq tidak mengembalikan pilihan jawaban.")
        article = _extract_json((choices[0].get("message") or {}).get("content") or "")
        usage = data.get("usage") or {}
        attempt = {
            "provider": "Groq",
            "status": "success",
            "model": model,
            "usage": {
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
                "total_tokens": usage.get("total_tokens"),
            },
        }
        return article, "Groq", [attempt]
    except Exception as exc:
        message = str(exc)[:900]
        attempt = {
            "provider": "Groq",
            "status": "failed",
            "model": model,
            "error": message,
            "cooldown_seconds": _cooldown_hint(message),
        }
        raise RuntimeError(
            "Groq gagal menulis artikel; tidak ada fallback berbayar atau provider lain. "
            "Draft harus ditahan dan dicoba lagi setelah kuota pulih. "
            + json.dumps([attempt], ensure_ascii=False)
        ) from exc
