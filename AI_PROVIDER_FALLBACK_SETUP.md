# 7.SPORT — konfigurasi AI fallback (prototype)

Prototype ini terisolasi dari workflow produksi Ajel dan tidak menulis ke `news.json`.

## Urutan penulisan

1. **Groq** — dicoba lebih dahulu untuk menulis dari paket fakta yang sudah diverifikasi.
2. **Gemini** — jika Groq gagal, naskah dari panggilan riset Gemini yang sama dipakai kembali (tidak mengirim panggilan kedua).
3. **OpenRouter** — hanya model dengan akhiran `:free` yang diizinkan.
4. **Claude** — nonaktif secara default karena API Anthropic dapat menimbulkan biaya.

## GitHub Actions secrets

Tambahkan melalui **Settings → Secrets and variables → Actions → Secrets**. Jangan mengirim API key melalui chat atau menaruhnya di kode.

| Secret | Wajib? | Kegunaan |
|---|---|---|
| `GEMINI_API_KEY` | Saat ini ya | Riset fakta dengan Google Search grounding. |
| `GROQ_API_KEY` | Opsional | Penulis utama. |
| `OPENROUTER_API_KEY` | Opsional | Penulis cadangan dengan model gratis. |
| `ANTHROPIC_API_KEY` | Opsional | Tidak digunakan kecuali diaktifkan secara eksplisit. |

## GitHub Actions variables (bukan secrets)

Tambahkan melalui tab **Variables** jika ingin mengganti model. Nilai default sudah tersedia di kode.

| Variable | Default |
|---|---|
| `GROQ_MODEL` | `llama-3.3-70b-versatile` |
| `OPENROUTER_MODEL` | `meta-llama/llama-3.3-70b-instruct:free` |
| `ALLOW_CLAUDE_API` | kosong / false |
| `CLAUDE_MODEL` | `claude-3-5-haiku-latest` |

**Pencegah biaya:** OpenRouter ditolak jika nama model tidak berakhiran `:free`. Claude tetap nonaktif kecuali variable `ALLOW_CLAUDE_API` diubah menjadi `true` secara sengaja. Jangan aktifkan Claude jika tidak menyetujui potensi biaya API.

## Batas keamanan yang disengaja

- Gemini masih menjadi tahap riset fakta dan Google Search grounding. Jika tahap riset ini gagal atau kuotanya habis, prototype menahan artikel. Provider penulis lain tidak boleh mengarang fakta untuk menggantikannya.
- Jika riset berhasil, Groq dicoba dahulu. Naskah Gemini yang sudah dibuat dalam panggilan riset yang sama digunakan sebagai cadangan tanpa panggilan Gemini kedua.
- OpenRouter/Claude hanya digunakan bila naskah Gemini tidak dapat dipakai dan provider sebelumnya gagal.
- Error, provider yang dicoba, dan perkiraan cooldown (jika terdeteksi) dicatat dalam artifact JSON.
- Claude API tidak dianggap gratis dan tidak pernah diaktifkan otomatis.
- Semua hasil tetap berupa draft untuk pemeriksaan manusia; tidak ada publikasi otomatis.
- Workflow prototype tetap manual-only dan tidak mengubah workflow Ajel, fixtures, frontend, maupun `news.json`.

## Tahap lanjutan sebelum otomatisasi penuh

Untuk menghilangkan Gemini sebagai satu-satunya tahap riset, kita perlu menambahkan sumber pencarian fakta non-AI yang stabil dan bisa mengembalikan sumber resmi serta independen. Tanpa paket fakta yang lolos verifikasi, sistem harus tetap menahan artikel.
