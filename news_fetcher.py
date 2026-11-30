# ==========================================
# FOOTBALL PULSE AI - NEWS FETCHER
# Versi 6.9 - klasifikasi fokus judul + deduplikasi lintas bahasa
# Otomatis tanpa AI; menggunakan secret API key Ajel yang sudah tersimpan
# Sumber utama: kategori olahraga Ajel Indonesia dan Sports Ajel English
# RSS resmi Ajel dipakai sebagai fallback jika API gagal/kosong
# ==========================================

import os
import re
import json
import html
import hashlib
import logging
import urllib.request
import urllib.error
import difflib
from html.parser import HTMLParser
import unicodedata
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl


# ==========================================
# KONFIGURASI
# ==========================================

AJEL_BASE_URL = "https://ajel.sa/api/wire"
AJEL_LANGUAGE = "id"
AJEL_SECTION = "olahraga"
AJEL_PAGE_SIZE = 20
AJEL_MAX_PAGES = 6

OUTPUT_FILE = Path("news.json")
MAX_NEWS = 30
REQUEST_TIMEOUT = 30
USER_AGENT = "FootballPulseAI/6.9 (+https://huggingface.co/spaces/petrovic111/football-pulse-ai)"

AJEL_RSS_FEEDS = {
    "id": {
        "url": "https://indonesian.ajel.sa/rss.xml",
        "source": "Ajel Indonesia",
        "attribution_text": "Sumber: Ajel"
    },
    "en": {
        "url": "https://english.ajel.sa/rss.xml",
        "source": "Ajel English",
        "attribution_text": "Source: Ajel"
    },
    "ar": {
        "url": "https://ajel.sa/rss.xml",
        "source": "Ajel Sport (Arabic)",
        "attribution_text": "المصدر: صحيفة عاجل"
    }
}

# Secret GitHub: AJEL_WIRE_API_KEY
# Jangan pernah menulis API key langsung di file atau URL.
AJEL_API_KEY = os.environ.get("AJEL_WIRE_API_KEY", "").strip()

# Gemini AI Studio: opsional, untuk membuat DRAFT editorial.
# Naskah yang lolos validasi diterbitkan otomatis; materi tidak memadai tetap ditahan.
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
GEMINI_MAX_DRAFTS_PER_RUN = 5
GEMINI_TIMEOUT = 45



# ==========================================
# LOGGING
# ==========================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
log = logging.getLogger("football-pulse-ai")


# ==========================================
# FILTER KONTEN YANG TIDAK DIINGINKAN
# ==========================================

EXCLUDED_KEYWORDS = [
    "quiz", "quizzes", "brainteaser", "football daily",
    "podcast", "who am i?", "crossword", "fantasy football",
    "listen:", "bbc sounds"
]

WOMENS_FOOTBALL_KEYWORDS = [
    "women's football", "womens football", "women football",
    "women's soccer", "womens soccer", "women soccer",
    "women's champions league", "womens champions league",
    "women champions league", "women's super league",
    "womens super league", "women's world cup", "womens world cup",
    "women's euro", "womens euro", "women's olympic football",
    "women's team", "women's teams", "women's game",
    "barcelona femeni", "barcelona femení", "arsenal wfc",
    "chelsea women", "manchester city women", "manchester united women",
    "lionesses", "uwcl", "female footballers",

    # Istilah sepak bola wanita dalam Bahasa Indonesia
    "sepak bola wanita", "sepak bola putri",
    "sepakbola wanita", "sepakbola putri",
    "timnas putri", "tim nasional putri",
    "timnas sepak bola putri",
    "tim nasional sepak bola putri",
    "tim sepak bola putri",
    "tim sepakbola putri",
    "liga sepak bola wanita", "liga sepak bola putri",
    "pemain wanita", "pemain putri",
    "pesepak bola wanita", "pesepak bola putri",
    "كرة القدم النسائية", "كرة القدم للسيدات",
    "دوري السيدات", "منتخب السيدات"
]

SAUDI_PRO_LEAGUE_KEYWORDS = [
    "saudi pro league",
    "roshn saudi league",
    "roshn league",
    "liga pro saudi",
    "liga profesional arab saudi",
    "liga arab saudi",
    "liga saudi",
    "dawrī roshn",
    "دوري روشن",
    "دوري المحترفين السعودي"
]

# Klub-klub Saudi yang sering menjadi pokok berita liga domestik.
# Berita mereka tetap dapat lolos jika konteks jelas menyebut kompetisi
# internasional yang termasuk cakupan Football Pulse AI.
SAUDI_CLUB_KEYWORDS = [
    "al-hilal", "al hilal", "al-nassr", "al nassr",
    "al-ittihad", "al ittihad", "al-ahli", "al ahli",
    "al-shabab", "al shabab", "al-fateh", "al fateh",
    "al-fayha", "al fayha", "al-qadsiah", "al qadsiah",
    "al-raed", "al raed", "al-kholood", "al kholood",
    "al-ettifaq", "al ettifaq", "al-riyadh", "al riyadh",
    "damac", "abha", "neom sc"
]

LIVE_OR_VIDEO_KEYWORDS = [
    "live blog", "live updates", "minute-by-minute",
    "as it happened", "live commentary", "match commentary",
    "follow live", "follow minute by minute",
    "watch highlights", "video highlights", "extended highlights",
    "match highlights", "cuplikan pertandingan", "video gol"
]

# Football Pulse AI berfokus pada sepak bola asosiasi (lapangan),
# bukan cabang terpisah seperti beach soccer atau futsal.
NON_ASSOCIATION_FOOTBALL_KEYWORDS = [
    "beach soccer", "beach football",
    "sepak bola pantai", "sepakbola pantai",
    "futsal", "indoor soccer", "indoor football"
]


# ==========================================
# KATEGORI KOMPETISI
# ==========================================

COMPETITION_CATEGORIES = {
    "Saudi First Division": [
        "saudi first division", "first division league",
        "yelo league", "liga yelo", "liga divisi satu",
        "divisi satu arab saudi"
    ],
    "Africa Cup of Nations": [
        "africa cup of nations", "afcon", "piala afrika",
        "piala negara-negara afrika"
    ],
    "CAF Champions League": [
        "caf champions league", "african champions league",
        "liga champions afrika", "liga champions afrika"
    ],
    # Kompetisi Asia tingkat kedua harus diperiksa sebelum kata kunci
    # umum Liga Champions Asia milik kompetisi Elite.
    "AFC Champions League Two": [
        "afc champions league two", "afc champions league 2",
        "acl two", "acl2", "liga champions asia 2",
        "liga champions asia dua", "champions league asia 2",
        "asian champions league two"
    ],
    "AFC Champions League Elite": [
        "afc champions league elite", "acl elite",
        "liga champions asia elite", "liga champions asia elit",
        "champions league asia elite", "asian champions league elite",
        # Ajel kadang menulis nama kompetisi Elite hanya sebagai
        # "Liga Champions Asia" tanpa kata Elite.
        "liga champions asia", "champions league asia"
    ],
    "Gulf Club Champions League": [
        "gulf club champions league", "gulf champions league",
        "gcc champions league", "liga champions klub teluk",
        "liga champions teluk", "champions league teluk",
        "champions league klub teluk"
    ],
    "UEFA Champions League": [
        "uefa champions league", "champions league europe",
        "champions league eropa", "liga champions eropa",
        "liga champions uefa", "دوري أبطال أوروبا"
    ],
    "Premier League": [
        "premier league", "liga inggris", "الدوري الإنجليزي الممتاز"
    ],
    "LaLiga": [
        "laliga", "la liga", "liga spanyol", "الدوري الإسباني"
    ],
    "Serie A": [
        "serie a", "liga italia", "الدوري الإيطالي"
    ],
    "Bundesliga": [
        "bundesliga", "liga jerman", "الدوري الألماني"
    ],
    "Ligue 1": [
        "ligue 1", "liga prancis", "الدوري الفرنسي"
    ],
    "Europa League": [
        "uefa europa league", "europa league", "liga europa",
        "الدوري الأوروبي"
    ],
    "Conference League": [
        "uefa conference league", "conference league",
        "liga konferensi eropa", "دوري المؤتمر الأوروبي"
    ],
    "Liga 1 Indonesia": [
        "bri super league", "super league indonesia",
        "indonesia super league", "liga 1 indonesia",
        "bri liga 1", "liga 1", "liga indonesia",
        "super league"
    ]
}

INDONESIA_TEAM_KEYWORDS = [
    "timnas indonesia", "tim nasional indonesia",
    "indonesia national team", "indonesia national football team",
    "indonesia men's national team", "indonesia squad",
    "indonesia football team", "garuda squad", "skuad garuda",
    "timnas garuda", "tim nasional garuda"
]

NATIONAL_TEAM_KEYWORDS = [
    "national team", "tim nasional", "timnas",
    "international friendly", "friendly internasional",
    "laga persahabatan internasional", "pertandingan persahabatan",
    "laga persahabatan", "uji coba internasional",
    "uji coba tim nasional", "friendly match",
    "timnas inggris", "timnas jepang", "timnas korea",
    "timnas brasil", "timnas argentina", "timnas prancis",
    "timnas jerman", "timnas spanyol", "timnas italia",
    "timnas portugal", "timnas belanda", "timnas kroasia",
    "timnas maroko", "timnas senegal", "timnas nigeria",
    "england squad", "england national team",
    "scotland squad", "scotland national team",
    "wales squad", "wales national team",
    "northern ireland squad", "republic of ireland squad",
    "croatia squad", "croatia national team",
    "france national team", "france squad",
    "germany national team", "germany squad",
    "spain national team", "spain squad",
    "italy national team", "italy squad",
    "portugal national team", "portugal squad",
    "netherlands national team", "netherlands squad",
    "belgium national team", "belgium squad",
    "switzerland national team", "switzerland squad",
    "austria national team", "austria squad",
    "denmark national team", "denmark squad",
    "sweden national team", "sweden squad",
    "norway national team", "norway squad",
    "poland national team", "poland squad",
    "brazil national team", "brazil squad",
    "argentina national team", "argentina squad",
    "uruguay national team", "colombia national team",
    "japan national team", "south korea national team",
    "australia national team", "morocco national team",
    "senegal national team", "nigeria national team",
    "united states national team", "mexico national team"
]

# Klasifikasi klub berdasarkan liga domestik yang menjadi fokus.
CLUB_CATEGORIES = {
    "Premier League": [
        "manchester united", "man utd", "man united",
        "manchester city", "man city", "liverpool",
        "arsenal", "chelsea", "tottenham", "spurs",
        "newcastle united", "newcastle", "aston villa",
        "everton", "brighton", "west ham", "nottingham forest",
        "crystal palace", "brentford", "fulham", "bournemouth",
        "wolves", "sunderland", "leeds united", "leeds"
    ],
    "LaLiga": [
        "real madrid", "barcelona", "atletico madrid",
        "atlético madrid", "sevilla", "valencia",
        "villarreal", "athletic bilbao", "real sociedad",
        "girona", "real betis"
    ],
    "Serie A": [
        "inter milan", "internazionale", "ac milan",
        "juventus", "napoli", "roma", "lazio", "atalanta",
        "fiorentina", "bologna"
    ],
    "Bundesliga": [
        "bayern munich", "bayern münchen", "borussia dortmund",
        "bayer leverkusen", "rb leipzig", "eintracht frankfurt",
        "stuttgart", "wolfsburg"
    ],
    "Ligue 1": [
        "paris saint-germain", "paris saint germain", "psg",
        "marseille", "monaco", "lyon", "lille", "nice"
    ]
}

FOOTBALL_CONTEXT_KEYWORDS = [
    "sepak bola", "football", "soccer", "klub sepak bola",
    "pemain sepak bola", "pesepak bola", "pertandingan",
    "liga sepak bola", "tim sepak bola", "gol", "mencetak gol",
    "striker", "penyerang", "bek", "kiper", "gelandang",
    "pelatih", "manajer", "transfer pemain", "bursa transfer",
    "timnas", "tim nasional", "liga champions", "premier league",
    "laliga", "la liga", "serie a", "bundesliga", "ligue 1",
    "europa league", "conference league", "liga 1 indonesia",
    "كرة القدم", "كرة القدم الأوروبية", "الدوري الإنجليزي",
    "الدوري الإسباني", "الدوري الإيطالي", "الدوري الألماني",
    "الدوري الفرنسي", "دوري أبطال أوروبا", "الدوري الأوروبي",
    "لاعب", "مدرب", "انتقالات",
    # Nama klub/pemain dan kompetisi membantu RSS Inggris dan Arab
    # tanpa memakai kata Arab umum yang bisa memicu berita non-sepak bola.
    "arsenal", "manchester city", "manchester united", "liverpool",
    "chelsea", "tottenham", "nottingham forest", "newcastle united",
    "real madrid", "barcelona", "atletico madrid", "juventus", "como",
    "bayern", "borussia dortmund", "bayer leverkusen", "rb leipzig",
    "paris saint-germain", "psg", "inter milan", "ac milan", "napoli",
    "feyenoord", "ajax", "deportivo", "cristiano ronaldo",
    "jamal musiala", "premier league", "laliga", "la liga", "serie a",
    "bundesliga", "ligue 1", "champions league", "europa league",
    "conference league", "u-17 world cup", "fifa world cup",
    "كريستيانو رونالدو", "جمال موسيالا", "بايرن", "برشلونة",
    "ريال مدريد", "ليفربول", "مانشستر سيتي", "مانشستر يونايتد",
    "أرسنال", "تشيلسي", "يوفنتوس", "ميلان", "باريس سان جيرمان",
    "أياكس", "فينورد", "الدوري الإنجليزي الممتاز",
    "الدوري الإسباني", "الدوري الإيطالي", "الدوري الألماني",
    "دوري أبطال أوروبا", "الدوري الأوروبي"
]


# Prioritas editorial 7.SPORT: berita sepak bola Eropa.
# Artikel harus sudah lolos filter sepak bola umum dan filter pengecualian.
EUROPEAN_FOOTBALL_KEYWORDS = [
    # Kompetisi Eropa
    "premier league", "english premier league", "laliga", "la liga",
    "serie a", "bundesliga", "ligue 1", "championship",
    "scottish premiership", "eredivisie", "primeira liga",
    "liga portugal", "super lig", "jupiler pro league",
    "uefa champions league", "champions league", "europa league",
    "conference league", "uefa super cup", "uefa nations league",
    "euro 2028", "european championship", "piala eropa",
    "liga inggris", "liga spanyol", "liga italia", "liga jerman",
    "liga prancis", "liga belanda", "liga portugal",
    "liga konferensi eropa", "liga europa", "liga champions eropa",
    "دوري أبطال أوروبا", "الدوري الأوروبي", "الدوري الإنجليزي",
    "الدوري الإسباني", "الدوري الإيطالي", "الدوري الألماني",
    "الدوري الفرنسي",

    # Klub Eropa (termasuk di luar lima liga utama)
    "arsenal", "chelsea", "liverpool", "manchester united",
    "manchester city", "tottenham", "nottingham forest", "newcastle",
    "aston villa", "everton", "brighton", "west ham", "fulham",
    "crystal palace", "brentford", "bournemouth", "real madrid",
    "barcelona", "atletico madrid", "atlético madrid", "sevilla",
    "real sociedad", "villarreal", "real betis", "girona",
    "inter milan", "internazionale", "ac milan", "juventus",
    "napoli", "roma", "lazio", "atalanta", "fiorentina", "bologna",
    "bayern munich", "bayern münchen", "borussia dortmund",
    "bayer leverkusen", "rb leipzig", "eintracht frankfurt",
    "paris saint-germain", "psg", "marseille", "monaco", "lyon",
    "lille", "ajax", "psv", "feyenoord", "benfica", "porto",
    "sporting cp", "celtic", "rangers", "galatasaray", "fenerbahce",
    "fenerbahçe", "besiktas", "beşiktaş", "club brugge",
    "olympiacos", "shakhtar donetsk", "dinamo zagreb",

    # Negara/tim nasional Eropa
    "england", "scotland", "wales", "northern ireland", "ireland",
    "france", "germany", "spain", "italy", "portugal", "netherlands",
    "holland", "belgium", "switzerland", "austria", "denmark",
    "sweden", "norway", "finland", "poland", "croatia", "serbia",
    "bosnia", "slovenia", "slovakia", "czech republic", "czechia",
    "ukraine", "turkey", "romania", "greece", "hungary", "albania",
    "georgia", "iceland", "montenegro", "north macedonia",
    "timnas inggris", "timnas prancis", "timnas jerman",
    "timnas spanyol", "timnas italia", "timnas portugal",
    "timnas belanda", "timnas belgia", "timnas kroasia"
]


# ==========================================
# UTILITAS TEKS, TANGGAL, DAN URL
# ==========================================

def clean_text(value):
    """Membersihkan HTML dan whitespace tanpa mengubah isi kalimat."""
    if value is None:
        return ""

    if not isinstance(value, str):
        value = str(value)

    value = html.unescape(value)
    value = re.sub(r"<script\b[^>]*>.*?</script>", " ", value,
                   flags=re.IGNORECASE | re.DOTALL)
    value = re.sub(r"<style\b[^>]*>.*?</style>", " ", value,
                   flags=re.IGNORECASE | re.DOTALL)
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def normalize_text(value):
    value = clean_text(value).casefold()
    value = unicodedata.normalize("NFKC", value)
    return value


def parse_datetime(value):
    if not value:
        return ""

    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(
                value, tz=timezone.utc
            ).isoformat()
        except (ValueError, OverflowError, OSError):
            return ""

    value = str(value).strip()

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError):
        return ""


def date_timestamp(value):
    try:
        parsed = datetime.fromisoformat(
            str(value).replace("Z", "+00:00")
        )
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except (TypeError, ValueError, OverflowError):
        return 0


def canonical_url(url):
    if not url:
        return ""

    try:
        parts = urlsplit(str(url).strip())
        tracking = {
            "utm_source", "utm_medium", "utm_campaign",
            "utm_content", "utm_term", "at_medium",
            "at_campaign", "fbclid", "gclid"
        }
        query = [
            (key, value)
            for key, value in parse_qsl(parts.query)
            if key.lower() not in tracking
        ]
        return urlunsplit((
            parts.scheme, parts.netloc, parts.path,
            urlencode(query), ""
        ))
    except Exception:
        return str(url).strip()


def make_article_id(article_id, url):
    seed = str(article_id or canonical_url(url) or "").strip()
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


# ==========================================
# REQUEST AJEL WIRE
# ==========================================

def ajel_get(path, params=None):
    if not AJEL_API_KEY:
        raise RuntimeError(
            "Secret AJEL_WIRE_API_KEY belum tersedia di environment."
        )

    query = urlencode(params or {})
    url = f"{AJEL_BASE_URL}{path}"
    if query:
        url = f"{url}?{query}"

    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
            "x-api-key": AJEL_API_KEY
        },
        method="GET"
    )

    with urllib.request.urlopen(
        request, timeout=REQUEST_TIMEOUT
    ) as response:
        raw = response.read()

    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError(
            f"Respons Ajel bukan JSON UTF-8 yang valid: {error}"
        ) from error


# ==========================================
# PEMERIKSAAN IZIN DAN ATRIBUSI AJEL
# ==========================================

def usage_permissions(article):
    usage = article.get("usage") or {}
    if not isinstance(usage, dict):
        usage = {}

    # Artikel hanya diproses jika izin publikasi ulang dan penggunaan
    # komersial dinyatakan secara eksplisit oleh metadata Ajel.
    republication = usage.get(
        "republication_allowed",
        usage.get("republish_allowed")
    )
    commercial = usage.get("commercial_use_allowed")

    return republication is True and commercial is True


def get_attribution(article, source_url):
    attribution = article.get("attribution") or {}
    if not isinstance(attribution, dict):
        attribution = {}

    brand = (
        attribution.get("brand")
        or attribution.get("brand_latin")
        or "Ajel"
    )
    text = attribution.get("text") or f"Sumber: {brand}"
    url = attribution.get("url") or source_url

    return {
        "brand": clean_text(brand),
        "text": clean_text(text),
        "url": canonical_url(url)
    }


def get_reusable_image(article):
    """
    Hanya mengambil media gambar yang ditandai reuse_allowed=true.
    Media tanpa izin eksplisit tidak digunakan.
    """
    media_items = article.get("media") or []
    if not isinstance(media_items, list):
        return ""

    for media in media_items:
        if not isinstance(media, dict):
            continue

        media_type = str(media.get("type") or "").lower()
        media_url = str(media.get("url") or "").strip()

        if media.get("reuse_allowed") is not True:
            continue
        if not media_url.startswith(("https://", "http://")):
            continue
        if media_type not in ("image", "photo", "thumbnail", "cover"):
            continue

        return media_url

    return ""

def _plain_metadata(value):
    value = html.unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    return re.sub(r"\s+", " ", value).strip()


def find_commons_image(article):
    """
    Cari foto Wikimedia Commons dengan lisensi yang dapat digunakan ulang
    secara komersial. Hasil wajib punya kecocokan konteks dengan berita;
    foto lapangan generik atau hasil yang tidak relevan tidak digunakan.
    """
    clubs = article.get("related_clubs") or []
    club_names = [
        str(item.get("name", "")).strip()
        for item in clubs if isinstance(item, dict) and item.get("name")
    ]
    source_title = str(
        article.get("source_title") or article.get("title") or ""
    ).strip()

    queries = []
    if club_names:
        queries.extend(
            [f'"{club_names[0]}" football', f'"{club_names[0]}"']
        )
    if source_title:
        queries.append(source_title[:120])

    accepted_prefixes = ("cc by", "cc0", "public domain", "pdm")
    stop_words = {
        "the", "and", "for", "with", "from", "after", "before", "over",
        "under", "into", "onto", "their", "his", "her", "its", "they",
        "them", "that", "this", "who", "what", "when", "where", "how",
        "closer", "edges", "dream", "playing", "alongside", "son",
        "exit", "defeat", "following", "match", "football", "soccer",
        "news", "report", "latest", "in", "on", "at", "to", "of", "a",
        "an", "is", "are", "was", "were", "be", "as", "by"
    }

    def words(value):
        normalized = unicodedata.normalize("NFKD", value).casefold()
        return {
            token for token in re.findall(r"[a-z0-9]+", normalized)
            if len(token) >= 3 and token not in stop_words
        }

    title_terms = words(source_title)
    api = "https://commons.wikimedia.org/w/api.php"
    checked_titles = set()

    for query in queries[:3]:
        params = {
            "action": "query", "format": "json", "generator": "search",
            "gsrsearch": f"filetype:bitmap {query}", "gsrnamespace": 6,
            "gsrlimit": 12, "prop": "imageinfo",
            "iiprop": "url|extmetadata", "iiurlwidth": 960
        }
        request = urllib.request.Request(
            api + "?" + urlencode(params),
            headers={"User-Agent": USER_AGENT + " (image license verification)"}
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except Exception as error:
            log.warning(
                "Pencarian Wikimedia Commons gagal untuk '%s': %s",
                query, error
            )
            continue

        pages = (payload.get("query") or {}).get("pages") or {}
        for page in pages.values():
            page_title = str(page.get("title") or "")
            if page_title in checked_titles:
                continue
            checked_titles.add(page_title)

            # Relevansi dinilai dari nama klub atau kata bermakna pada judul
            # sumber. Nama klub yang sama sudah cukup; tanpa klub, perlu
            # sedikitnya dua kata kunci agar foto generik tidak lolos.
            page_normalized = normalize_text(page_title.replace("_", " "))
            club_match = any(
                normalize_text(name) in page_normalized
                for name in club_names if len(name.strip()) >= 3
            )
            title_overlap = title_terms & words(page_title.replace("_", " "))
            if not club_match and len(title_overlap) < 2:
                continue

            info_list = page.get("imageinfo") or []
            if not info_list:
                continue
            info = info_list[0]
            metadata = info.get("extmetadata") or {}
            license_name = _plain_metadata(
                (metadata.get("LicenseShortName") or {}).get("value")
            )
            license_lower = license_name.casefold()
            if not any(
                license_lower.startswith(prefix)
                for prefix in accepted_prefixes
            ):
                continue
            if "noncommercial" in license_lower or "no derivatives" in license_lower:
                continue

            image_url = info.get("thumburl") or info.get("url") or ""
            page_url = info.get("descriptionurl") or (
                "https://commons.wikimedia.org/wiki/"
                + page_title.replace(" ", "_")
            )
            if not image_url.startswith("https://") or not page_url.startswith("https://"):
                continue

            artist = _plain_metadata(
                (metadata.get("Artist") or {}).get("value")
            )
            credit = _plain_metadata(
                (metadata.get("Credit") or {}).get("value")
            )
            author = artist or credit or "Kontributor Wikimedia Commons"
            license_url = _plain_metadata(
                (metadata.get("LicenseUrl") or {}).get("value")
            )
            return {
                "image_url": image_url,
                "image_credit": (
                    f"Foto: {author} · {license_name} · Wikimedia Commons"
                ),
                "image_license": license_name,
                "image_license_url": license_url,
                "image_page_url": page_url,
                "image_source": "Wikimedia Commons"
            }

    return None

def add_fallback_images(articles):
    """Lengkapi foto artikel Ajel tanpa gambar dengan foto Commons berlisensi."""
    added = 0
    for article in articles:
        if article.get("image_url"):
            continue
        if article.get("source_language", article.get("language", "id")) == "id":
            continue
        if article.get("editorial_status") not in ("approved", "published"):
            continue
        image = find_commons_image(article)
        if not image:
            log.info("Tidak ditemukan foto Commons berlisensi yang cocok: %s", article.get("title"))
            continue
        article.update(image)
        added += 1
        log.info("Foto Commons berlisensi ditambahkan: %s (%s)", article.get("title"), image["image_license"])
    log.info("Foto alternatif Commons ditambahkan: %s", added)
    return articles


# ==========================================
# FILTER DAN KLASIFIKASI BERITA
# ==========================================

def contains_any(text, keywords):
    """
    Cocokkan kata/frasa secara utuh, bukan sebagai potongan kata.
    Contoh: 'pelatih' tidak boleh cocok dengan 'pelatihan',
    dan 'gol' tidak boleh cocok dengan bagian kata lain.
    """
    normalized = normalize_text(text)

    for keyword in keywords:
        phrase = normalize_text(keyword)
        if not phrase:
            continue

        pattern = r"(?<!\w)" + re.escape(phrase) + r"(?!\w)"
        if re.search(pattern, normalized, flags=re.UNICODE):
            return True

    return False


def is_womens_football(text):
    return contains_any(text, WOMENS_FOOTBALL_KEYWORDS)


def is_saudi_pro_league_story(text):
    text = normalize_text(text)

    # Penyebutan kompetisi domestik secara eksplisit selalu disaring.
    if contains_any(text, SAUDI_PRO_LEAGUE_KEYWORDS):
        return True

    # Nama klub Saudi saja tidak cukup untuk menyimpulkan bahwa berita
    # membahas Saudi Pro League. Harus ada konteks laga/kompetisi domestik.
    mentions_saudi_club = contains_any(text, SAUDI_CLUB_KEYWORDS)
    if not mentions_saudi_club:
        return False

    mentions_international_competition = contains_any(
        text,
        [
            "champions league", "liga champions",
            "afc champions league", "acl elite",
            "fifa club world cup", "piala dunia antarklub"
        ]
    )
    if mentions_international_competition:
        return False

    domestic_match_context = [
        "pertandingan", "laga", "mengalahkan", "dikalahkan",
        "menang", "kalah", "imbang", "hasil pertandingan",
        "klasemen", "poin", "pekan ke", "matchday",
        "league match", "liga domestik", "domestic league",
        "saudi league", "liga saudi",
        "الدوري السعودي", "دوري روشن", "دوري المحترفين السعودي"
    ]
    return contains_any(text, domestic_match_context)


def relevance_rejection_reason(title, summary, section_slug=""):
    """
    Mengembalikan alasan penolakan agar isi RSS dapat diaudit.
    Fungsi ini tidak mengubah kebijakan filter.
    """
    content = normalize_text(f"{title} {summary}")

    if not title.strip():
        return "judul_kosong"
    if is_womens_football(content):
        return "sepak_bola_wanita"
    if is_saudi_pro_league_story(content):
        return "saudi_pro_league"
    if contains_any(content, NON_ASSOCIATION_FOOTBALL_KEYWORDS):
        return "cabang_sepak_bola_di_luar_cakupan"
    if contains_any(content, EXCLUDED_KEYWORDS):
        return "kata_kunci_dikecualikan"
    if contains_any(content, LIVE_OR_VIDEO_KEYWORDS):
        return "live_atau_video"
    if not contains_any(content, FOOTBALL_CONTEXT_KEYWORDS):
        return "tidak_ada_sinyal_sepak_bola"
    return ""


def is_relevant(title, summary, section_slug=""):
    return not relevance_rejection_reason(title, summary, section_slug)


def classify_article(title, summary):
    title_text = normalize_text(title)
    content = normalize_text(f"{title} {summary}")

    if contains_any(content, INDONESIA_TEAM_KEYWORDS):
        return "Timnas Indonesia"
    if contains_any(content, NATIONAL_TEAM_KEYWORDS):
        return "Tim Nasional"
    if contains_any(content, ["tim junior", "junior team", "youth team",
        "tim muda", "pemain muda", "youth squad", "under-17",
        "under 17", "u-17", "u17"]):
        return "Sepak Bola Usia Muda"

    # Kompetisi hanya ditetapkan bila disebut langsung pada judul.
    for category, keywords in COMPETITION_CATEGORIES.items():
        if contains_any(title_text, keywords):
            return category

    coach_terms = ["pelatih", "manajer", "manager", "coach", "head coach",
        "managerial", "melatih", "latih", "appoints", "appointed",
        "sacked", "dismissed", "resigns", "resigned", "return to coach"]
    if contains_any(title_text, coach_terms):
        return "Berita Klub"

    player_terms = ["transfer", "transfer pemain", "pindah", "bergabung",
        "gabung", "hengkang", "tinggalkan", "exit", "departure",
        "move to", "moved to", "left", "signs for", "joins"]
    if contains_any(title_text, player_terms):
        return "Berita Pemain"

    if contains_any(title_text, ["kiper", "penjaga gawang", "goalkeeper",
        "striker", "penyerang", "gelandang", "bek",
        "pemain kembali berlatih", "resumes training"]):
        return "Berita Pemain"

    match_context = ["vs", " v ", "beat", "defeat", "defeats", "thrash",
        "menang", "kalahkan", "mengalahkan", "takluk", "imbang", "draw",
        "clash", "match", "laga", "pertandingan", "round", "matchday",
        "points", "poin", "standings", "table", "klasemen", "win",
        "wins", "victory", "score", "gol"]
    if contains_any(title_text, match_context):
        for category, clubs in CLUB_CATEGORIES.items():
            if contains_any(title_text, clubs):
                return category

    if contains_any(title_text, ["tunjuk", "menunjuk",
        "pelatih sementara", "interim coach", "appoints",
        "appointed", "club", "klub"]):
        return "Berita Klub"
    return "Berita Sepak Bola"


# ==========================================
# MEMBANGUN RINGKASAN TANPA AI
# ==========================================

def make_summary(article):
    """
    Tanpa AI: gunakan summary Ajel yang sudah tersedia.
    Tidak membuat fakta, skor, kutipan, atau konteks baru.
    """
    summary = clean_text(article.get("summary") or "")

    if summary:
        return summary[:700].rstrip()

    # Beberapa respons detail mungkin menyediakan content_text.
    # Jika tidak ada summary, ambil kalimat pembuka secara konservatif.
    content = clean_text(
        article.get("content_text")
        or article.get("content")
        or ""
    )

    if not content:
        return ""

    sentences = re.split(r"(?<=[.!?])\s+", content)
    selected = " ".join(sentences[:2]).strip()
    return selected[:700].rstrip()

def has_substantial_source_material(article):
    """
    Menandai apakah API menyediakan bahan sumber yang cukup untuk
    proses penyuntingan manusia/AI berikutnya. Teks sumber tidak
    disalin ke news.json dan tidak dipublikasikan sebagai artikel.
    """
    if not isinstance(article, dict):
        return False

    candidates = (
        article.get("content_text")
        or article.get("content")
        or article.get("body")
        or article.get("article_body")
        or article.get("full_text")
        or ""
    )
    material = clean_text(candidates)
    return len(material) >= 10


class ArticleTextParser(HTMLParser):
    """Ambil teks dalam elemen article/main sebagai fallback ekstraksi HTML."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.parts = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in {"script", "style", "nav", "footer", "header", "aside"}:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag in {"article", "main"}:
            self.depth += 1
        if self.depth and tag in {"p", "h1", "h2", "h3", "li"}:
            self.parts.append("\\n")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in {"script", "style", "nav", "footer", "header", "aside"} and self.skip_depth:
            self.skip_depth -= 1
            return
        if self.skip_depth:
            return
        if tag in {"article", "main"} and self.depth:
            self.depth -= 1
        if self.depth and tag in {"p", "h1", "h2", "h3", "li"}:
            self.parts.append("\\n")

    def handle_data(self, data):
        if self.depth and not self.skip_depth and data.strip():
            self.parts.append(data.strip())


def _find_article_body(value):
    """Cari articleBody dalam JSON-LD tanpa mempercayai struktur tunggal."""
    if isinstance(value, dict):
        body = value.get("articleBody")
        if isinstance(body, str) and len(clean_text(body)) >= 10:
            return clean_text(body)
        for child in value.values():
            found = _find_article_body(child)
            if found:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_article_body(child)
            if found:
                return found
    return ""


def fetch_source_material(article):
    """
    Ambil bahan dari field body API atau halaman penerbit.
    Diagnostik hanya mencatat status dan panjang teks, bukan isi artikel.
    """
    if not isinstance(article, dict):
        return ""

    for key in ("content_text", "content", "body", "article_body", "full_text"):
        value = clean_text(article.get(key) or "")
        if len(value) >= 10:
            log.info(
                "[SUMBER][API] %s | field=%s | karakter=%s",
                article.get("source_url", ""), key, len(value)
            )
            return value[:16000]

    source_url = article.get("source_url") or ""
    if not source_url.startswith("https://"):
        log.info("[SUMBER][SKIP] URL sumber tidak valid: %s", source_url)
        return ""

    request = urllib.request.Request(
        source_url,
        headers={
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "id,en;q=0.9,ar;q=0.8",
            "User-Agent": USER_AGENT
        },
        method="GET"
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            status = getattr(response, "status", 200)
            content_type = response.headers.get("Content-Type", "")
            charset = response.headers.get_content_charset() or "utf-8"
            raw = response.read(2_000_000)
        page = raw.decode(charset, errors="replace")
        log.info(
            "[SUMBER][HTTP] %s | status=%s | type=%s | bytes=%s",
            source_url, status, content_type[:80], len(raw)
        )
    except Exception as error:
        log.warning("[SUMBER][HTTP-GAGAL] %s | %s", source_url, error)
        return ""

    scripts = re.findall(
        r"<script\\b[^>]*type=['\\\"]application/ld\\+json['\\\"][^>]*>(.*?)</script>",
        page, flags=re.IGNORECASE | re.DOTALL
    )
    jsonld_count = len(scripts)
    for script in scripts:
        try:
            structured = json.loads(html.unescape(script))
        except (ValueError, TypeError):
            continue
        body = _find_article_body(structured)
        if body:
            log.info(
                "[SUMBER][JSON-LD] %s | scripts=%s | karakter=%s",
                source_url, jsonld_count, len(body)
            )
            return body[:16000]
    log.info(
        "[SUMBER][JSON-LD-KOSONG] %s | scripts=%s",
        source_url, jsonld_count
    )

    article_match = re.search(
        r"<article\\b[^>]*>(.*?)</article\\s*>",
        page, flags=re.IGNORECASE | re.DOTALL
    )
    if article_match:
        fragment = re.sub(
            r"<(script|style|nav|footer|header|aside)\\b[^>]*>.*?</\\1\\s*>",
            " ", article_match.group(1), flags=re.IGNORECASE | re.DOTALL
        )
        fragment = re.sub(r"<[^>]+>", " ", fragment)
        text_value = clean_text(fragment)
        log.info(
            "[SUMBER][ARTICLE] %s | karakter=%s",
            source_url, len(text_value)
        )
        if len(text_value) >= 10:
            return text_value[:16000]
    else:
        log.info("[SUMBER][ARTICLE-TIDAK-DITEMUKAN] %s", source_url)

    parser = ArticleTextParser()
    try:
        parser.feed(page)
    except Exception as error:
        log.warning("[SUMBER][PARSER-GAGAL] %s | %s", source_url, error)
        return ""
    text_value = clean_text(" ".join(parser.parts))
    log.info(
        "[SUMBER][PARSER] %s | karakter=%s",
        source_url, len(text_value)
    )
    return text_value[:16000] if len(text_value) >= 10 else ""

def _parse_gemini_json(response_data):
    candidates = response_data.get("candidates") or []
    if not candidates:
        return None
    parts = (
        candidates[0].get("content", {}).get("parts", [])
        if isinstance(candidates[0], dict) else []
    )
    text_value = "".join(
        part.get("text", "") for part in parts if isinstance(part, dict)
    ).strip()
    text_value = re.sub(r"^\\s*\\x60{3}(?:json)?\\s*|\\s*\\x60{3}\\s*$", "", text_value, flags=re.IGNORECASE)
    try:
        result = json.loads(text_value)
    except (ValueError, TypeError):
        return None
    if not isinstance(result, dict):
        return None
    title = clean_text(result.get("title") or "")
    lead = clean_text(result.get("lead") or "")
    paragraphs = result.get("paragraphs")
    if not title or not lead or not isinstance(paragraphs, list):
        return None
    paragraphs = [
        clean_text(item) for item in paragraphs
        if isinstance(item, str) and clean_text(item)
    ][:5]
    if len(paragraphs) < 2:
        return None
    if any(len(item) < 60 for item in [lead] + paragraphs):
        return None
    return {"title": title[:180], "lead": lead[:500], "paragraphs": [p[:900] for p in paragraphs]}


def generate_editorial_draft(article, source_material, api_key=None, model=None):
    """Buat naskah Indonesia dari bahan sumber; hasil selalu perlu review."""
    api_key = (api_key or GEMINI_API_KEY).strip()
    model = (model or GEMINI_MODEL).strip()
    if not api_key or len(clean_text(source_material)) < 10:
        return None

    prompt = f'''Anda adalah editor berita sepak bola profesional untuk 7.SPORT.
Tulis ulang bahan sumber berikut menjadi artikel berita berbahasa Indonesia yang alami,
akurat, informatif, dan tidak meniru susunan kalimat sumber.

ATURAN WAJIB:
- Gunakan HANYA fakta yang benar-benar ada dalam bahan sumber.
- Jangan menambah skor, tanggal, kutipan, statistik, nama, alasan, kronologi,
  konteks, atau klaim yang tidak tertulis dalam bahan.
- Jangan mengarang detail untuk memanjangkan artikel. Jika bahan tidak cukup,
  kembalikan {{"title":"","lead":"","paragraphs":[]}} saja.
- Jangan menyalin kalimat panjang secara verbatim; parafrasekan secara substantif.
- Jangan menyebut bahwa teks dibuat AI.
- Buat judul berita ringkas, lead 1 paragraf, lalu 2 sampai 4 paragraf isi.
- Setiap paragraf harus menyampaikan informasi berbeda dan didukung sumber.
- Kembalikan JSON valid saja dengan format:
  {{"title":"...","lead":"...","paragraphs":["...","..."]}}

Judul sumber: {article.get("title", "")}
Ringkasan sumber: {article.get("summary", "")}
Kategori: {article.get("category", "")}
Tanggal terbit sumber: {article.get("published_at", "")}
URL sumber: {article.get("source_url", "")}

BAHAN SUMBER:
{clean_text(source_material)[:16000]}
'''

    endpoint = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + model + ":generateContent"
    )
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.35,
            "maxOutputTokens": 1400,
            "responseMimeType": "application/json"
        }
    }
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key
        },
        method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=GEMINI_TIMEOUT) as response:
            response_data = json.loads(response.read().decode("utf-8"))
        return _parse_gemini_json(response_data)
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:500]
        log.warning("Gemini API HTTP %s: %s", error.code, detail)
    except Exception as error:
        log.warning("Gemini gagal menyusun draft untuk %s: %s", article.get("id"), error)
    return None


def preserve_existing_editorials(news, existing_path=None):
    """
    Pertahankan naskah yang sudah terbit. Judul dan ringkasan publik selalu
    memakai naskah editorial Indonesia, bukan metadata judul sumber.
    """
    path = existing_path or OUTPUT_FILE
    try:
        old = json.loads(Path(path).read_text(encoding="utf-8"))
        old_articles = old.get("articles", [])
    except (OSError, ValueError, TypeError):
        return news

    old_by_id = {
        item.get("id"): item for item in old_articles
        if isinstance(item, dict) and item.get("id")
    }
    for article in news:
        previous = old_by_id.get(article.get("id"))
        if not previous:
            continue
        status = previous.get("editorial_status")
        content = previous.get("editorial_content")
        if status in {"approved", "needs_review", "published"} and isinstance(content, dict):
            article["editorial_status"] = "approved" if status == "approved" else "published"
            article["editorial_content"] = content
            article["source_language"] = article.get("source_language") or article.get("language") or "id"
            article["language"] = "id"
            if content.get("title"):
                article["source_title"] = article.get("source_title") or article.get("title")
                article["title"] = content["title"]
            if content.get("lead"):
                article["summary"] = content["lead"]
    return news


def prepare_editorial_drafts(news):
    """Terbitkan otomatis naskah yang lolos seluruh validasi editorial."""
    if not GEMINI_API_KEY:
        log.info("GEMINI_API_KEY belum disetel; tahap editorial AI dilewati.")
        return news

    generated = 0
    for article in news:
        if generated >= GEMINI_MAX_DRAFTS_PER_RUN:
            break
        if article.get("editorial_status") in {"approved", "published"}:
            continue
        if not article.get("source_url"):
            continue

        material = fetch_source_material(article)
        if len(material) < 10:
            article["editorial_status"] = "insufficient_source_material"
            continue

        draft = generate_editorial_draft(article, material)
        if draft:
            article["source_title"] = article.get("source_title") or article.get("title", "")
            article["editorial_content"] = draft
            article["editorial_status"] = "published"
            article["source_language"] = article.get("source_language") or article.get("language") or "id"
            article["language"] = "id"
            article["title"] = draft["title"]
            article["summary"] = draft["lead"]
            generated += 1
        else:
            article["editorial_status"] = "generation_failed"

    log.info("Artikel editorial lolos validasi dan diterbitkan: %s (maksimal %s per run)", generated, GEMINI_MAX_DRAFTS_PER_RUN)
    return news


# ==========================================
# RELASI ARTIKEL DENGAN KLUB
# ==========================================

# Nama kanonis dan alias yang cukup spesifik. Hindari alias generik
# seperti "United", "City", atau nama kota yang rawan salah cocok.
CLUB_DIRECTORY = {
    "Arsenal": ["arsenal"],
    "Aston Villa": ["aston villa"],
    "Bournemouth": ["bournemouth"],
    "Brentford": ["brentford"],
    "Brighton": ["brighton", "brighton and hove albion"],
    "Chelsea": ["chelsea"],
    "Crystal Palace": ["crystal palace"],
    "Everton": ["everton"],
    "Fulham": ["fulham"],
    "Leeds United": ["leeds united"],
    "Liverpool": ["liverpool"],
    "Manchester City": ["manchester city", "man city"],
    "Manchester United": ["manchester united", "man utd", "man united"],
    "Newcastle United": ["newcastle united"],
    "Nottingham Forest": ["nottingham forest"],
    "Sunderland": ["sunderland"],
    "Tottenham Hotspur": ["tottenham hotspur", "tottenham", "spurs"],
    "West Ham United": ["west ham united", "west ham"],
    "Wolverhampton Wanderers": ["wolverhampton wanderers", "wolves"],
    "Barcelona": ["fc barcelona", "barcelona"],
    "Real Madrid": ["real madrid"],
    "Atletico Madrid": ["atletico madrid", "atlético madrid"],
    "Athletic Club": ["athletic club", "athletic bilbao"],
    "Girona": ["girona"],
    "Real Betis": ["real betis"],
    "Real Sociedad": ["real sociedad"],
    "Sevilla": ["sevilla"],
    "Valencia": ["valencia"],
    "Villarreal": ["villarreal"],
    "Inter Milan": ["inter milan", "internazionale"],
    "AC Milan": ["ac milan"],
    "Juventus": ["juventus"],
    "Napoli": ["napoli"],
    "AS Roma": ["as roma", "roma"],
    "Lazio": ["lazio"],
    "Atalanta": ["atalanta"],
    "Bologna": ["bologna"],
    "Bayern Munich": ["bayern munich", "bayern münchen"],
    "Borussia Dortmund": ["borussia dortmund", "bvb"],
    "Bayer Leverkusen": ["bayer leverkusen"],
    "RB Leipzig": ["rb leipzig", "rasenballsport leipzig"],
    "Eintracht Frankfurt": ["eintracht frankfurt"],
    "Paris Saint-Germain": ["paris saint-germain", "paris saint germain", "psg"],
    "Marseille": ["olympique marseille", "olympique de marseille", "marseille"],
    "Monaco": ["as monaco", "monaco"],
    "Lyon": ["olympique lyonnais", "olympique lyon", "lyon"],
    "Lille": ["lille"],
    "Nice": ["ogc nice"],
    "Elche": ["elche", "elche cf"],
    "Pyramids FC": ["pyramids fc", "pyramids"],
    "Maghreb Fes": ["maghreb fes", "maghreb fès"],
    "Al Nassr": ["al-nassr", "al nassr"],
    "Al Hilal": ["al-hilal", "al hilal"],
    "Al Ittihad": ["al-ittihad", "al ittihad"],
    "Al Ahli": ["al-ahli", "al ahli"],
    "Al Taawoun": ["al-taawoun", "al taawoun"],
    "AlUla": ["alula", "al-ula"],
    "Al Adalah": ["al-adalah", "al adalah"],
    "Al Wehda": ["al-wehda", "al wehda"],
    "Sabah FC": ["sabah fc"],
    "Inter Miami": ["inter miami"],
    "Boca Juniors": ["boca juniors"],
    "River Plate": ["river plate"],
}

def club_slug(name):
    """Slug stabil untuk URL halaman klub."""
    slug = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", slug.lower()).strip("-")
    return slug

def extract_related_clubs(title, summary):
    """
    Mengembalikan klub yang disebut eksplisit dalam judul/ringkasan.
    Setiap klub hanya sekali; urutan mengikuti kemunculan pertama.
    Tidak menebak klub dari kategori kompetisi.
    """
    content = normalize_text(f"{title} {summary}")
    found = []

    for canonical_name, aliases in CLUB_DIRECTORY.items():
        positions = []
        for alias in aliases:
            phrase = normalize_text(alias)
            pattern = r"(?<!\w)" + re.escape(phrase) + r"(?!\w)"
            match = re.search(pattern, content, flags=re.UNICODE)
            if match:
                positions.append(match.start())

        if positions:
            found.append((min(positions), canonical_name))

    found.sort(key=lambda item: (item[0], item[1]))
    return [
        {"name": name, "slug": club_slug(name)}
        for _, name in found
    ]


# ==========================================
# KONVERSI ARTIKEL AJEL KE FORMAT FRONTEND
# ==========================================

def normalize_ajel_article(article, language="id"):
    if not isinstance(article, dict):
        return None

    title = clean_text(article.get("title") or "")
    summary = make_summary(article)

    source_url = canonical_url(
        article.get("canonical_url")
        or article.get("url")
        or ""
    )

    article_id = article.get("id")

    if not title or not source_url:
        return None

    # Status eksplisit yang menandakan artikel tidak layak tampil.
    status = str(article.get("status") or "").strip().lower()
    if status in {
        "withdrawn", "deleted", "removed",
        "unpublished", "draft", "retracted"
    }:
        return None

    # Wajib ada izin publikasi ulang dan komersial dari metadata.
    if not usage_permissions(article):
        log.info("Lewati artikel tanpa izin publikasi/komersial eksplisit: %s", title)
        return None

    if not summary:
        return None

    if not is_relevant(title, summary):
        return None

    category = classify_article(title, summary)

    # Jangan membuat kategori khusus Friendly Match atau Women's Football.
    if category in {"Friendly Match", "Women's Football"}:
        return None

    attribution = get_attribution(article, source_url)
    usage = article.get("usage") or {}
    if not isinstance(usage, dict):
        usage = {}

    return {
        "id": make_article_id(article_id, source_url),
        "title": title,
        "source_title": title,
        "summary": summary,
        "related_clubs": extract_related_clubs(title, summary),
        "category": category,
        "source": "Ajel",
        "source_url": source_url,
        "published_at": parse_datetime(article.get("published_at")),
        "image_url": get_reusable_image(article),
        "language": language,
        "status": "source_only",
        # Belum ada naskah editorial terverifikasi. Jangan tampilkan
        # placeholder sebagai artikel profesional.
        "editorial_status": (
            "source_material_available_needs_review"
            if has_substantial_source_material(article)
            else "insufficient_source_material"
        ),
        "editorial_content": None,
        "attribution": attribution,
        "attribution_required": usage.get("attribution_required", True),
        "license_source": "Ajel Wire Usage and Attribution Policy"
    }


# ==========================================
# PENGAMBILAN BERITA AJEL DENGAN PAGINATION
# ==========================================

def fetch_ajel_news():
    """
    Ambil berita dari kategori olahraga Ajel Wire berbahasa Indonesia.
    Feed Inggris tidak dipublikasikan agar kartu 7.SPORT konsisten berbahasa Indonesia.
    """
    feeds = {
        "id": {"section": "olahraga", "label": "Ajel Indonesia"}
    }

    collected = []
    successful_languages = 0

    for language, config in feeds.items():
        log.info(
            "Mengambil Ajel Wire API %s, section=%s...",
            config["label"], config["section"]
        )
        cursor = None
        seen_cursors = set()
        language_count = 0
        successful_pages = 0

        for page_number in range(1, AJEL_MAX_PAGES + 1):
            params = {
                "language": language,
                "section": config["section"],
                "limit": AJEL_PAGE_SIZE
            }
            if cursor:
                params["cursor"] = cursor

            try:
                payload = ajel_get("/v1/latest", params)
            except Exception as error:
                if successful_pages == 0:
                    log.exception(
                        "Ajel API %s gagal: %s", config["label"], error
                    )
                else:
                    log.warning(
                        "Ajel API %s gagal pada halaman %s: %s",
                        config["label"], page_number, error
                    )
                break

            if not isinstance(payload, dict):
                log.warning("Respons Ajel %s bukan objek JSON.", config["label"])
                break

            data = payload.get("data")
            if not isinstance(data, list):
                log.warning("Field data Ajel %s bukan daftar.", config["label"])
                break

            successful_pages += 1
            log.info(
                "Ajel API %s halaman %s: %s item mentah",
                config["label"], page_number, len(data)
            )

            for item in data:
                normalized = normalize_ajel_article(item, language)
                if normalized:
                    collected.append(normalized)
                    language_count += 1

            pagination = payload.get("pagination") or {}
            if not isinstance(pagination, dict):
                pagination = {}

            next_cursor = pagination.get("next_cursor")
            if not next_cursor:
                break

            next_cursor = str(next_cursor)
            if next_cursor in seen_cursors:
                log.warning(
                    "Cursor Ajel %s berulang; pagination dihentikan.",
                    config["label"]
                )
                break

            seen_cursors.add(next_cursor)
            cursor = next_cursor

        if successful_pages:
            successful_languages += 1

        log.info(
            "Ajel API %s selesai: %s halaman, %s berita sepak bola lolos",
            config["label"], successful_pages, language_count
        )

    log.info(
        "Ajel Wire API selesai: %s dari %s bahasa berhasil, %s berita lolos",
        successful_languages, len(feeds), len(collected)
    )

    if successful_languages == 0:
        raise RuntimeError("Ajel Wire API gagal untuk kedua bahasa.")

    return collected, successful_languages




# ==========================================
# PENGAMBILAN BERITA DARI RSS RESMI AJEL
# ==========================================

def xml_child_text(element, names):
    """Ambil teks elemen XML, termasuk tag dengan namespace."""
    if element is None:
        return ""

    wanted = set(names)
    for child in list(element):
        local_name = child.tag.rsplit("}", 1)[-1].lower()
        if local_name in wanted:
            return "".join(child.itertext()).strip()

    return ""


def parse_rss_datetime(value):
    if not value:
        return ""

    parsed = parse_datetime(value)
    if parsed:
        return parsed

    try:
        date_value = parsedate_to_datetime(value)
        if date_value.tzinfo is None:
            date_value = date_value.replace(tzinfo=timezone.utc)
        return date_value.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError):
        return ""


def normalize_rss_article(item, language, feed_config):
    title = clean_text(xml_child_text(item, ["title"]))
    source_url = canonical_url(xml_child_text(item, ["link"]))
    guid = clean_text(xml_child_text(item, ["guid"]))
    description = (
        xml_child_text(item, ["encoded"])
        or xml_child_text(item, ["description"])
        or ""
    )
    summary = clean_text(description)[:700].rstrip()

    if not title or not source_url or not summary:
        return None

    if not is_relevant(title, summary):
        return None

    category = classify_article(title, summary)
    if category in {"Friendly Match", "Women's Football"}:
        return None

    published = parse_rss_datetime(
        xml_child_text(item, ["pubdate", "published", "date"])
    )

    return {
        "id": make_article_id(guid or source_url, source_url),
        "title": title,
        "source_title": title,
        "summary": summary,
        "related_clubs": extract_related_clubs(title, summary),
        "category": category,
        "source": feed_config["source"],
        "source_url": source_url,
        "published_at": published,
        # RSS tidak memberikan metadata izin gambar per gambar.
        # Karena itu gambar RSS tidak digunakan otomatis.
        "image_url": "",
        "language": language,
        "source_language": language,
        "status": "source_only",
        "editorial_status": "insufficient_source_material",
        "editorial_content": None,
        "attribution": {
            "brand": "Ajel",
            "text": feed_config["attribution_text"],
            "url": source_url
        },
        "attribution_required": True,
        "license_source": "Ajel Official Syndication and Attribution Policy"
    }


def fetch_ajel_rss_news():
    """Ambil RSS resmi Ajel Indonesia, Inggris, dan Arab sebagai sumber tambahan."""
    collected = []
    successful_feeds = 0

    for language, config in AJEL_RSS_FEEDS.items():
        log.info("Mengambil RSS %s: %s", config["source"], config["url"])

        request = urllib.request.Request(
            config["url"],
            headers={
                "Accept": "application/rss+xml, application/xml, text/xml",
                "User-Agent": USER_AGENT
            },
            method="GET"
        )

        try:
            with urllib.request.urlopen(
                request, timeout=REQUEST_TIMEOUT
            ) as response:
                raw = response.read()

            root = ET.fromstring(raw)
            items = [
                element for element in root.iter()
                if element.tag.rsplit("}", 1)[-1].lower() == "item"
            ]

            successful_feeds += 1
            passed = 0
            rejected_examples = []

            for item in items:
                raw_title = clean_text(xml_child_text(item, ["title"]))
                raw_summary = clean_text(
                    xml_child_text(item, ["encoded"])
                    or xml_child_text(item, ["description"])
                    or ""
                )

                article = normalize_rss_article(item, language, config)
                if article:
                    collected.append(article)
                    passed += 1
                    if language == "en":
                        log.info(
                            "[RSS-EN][LOLOS][%s] %s",
                            article.get("category", "Tanpa kategori"),
                            raw_title
                        )
                elif language == "en" and raw_title:
                    reason = relevance_rejection_reason(raw_title, raw_summary)
                    log.info(
                        "[RSS-EN][TOLAK][%s] %s",
                        reason or "alasan_tidak_diketahui",
                        raw_title
                    )
                    if len(rejected_examples) < 10:
                        rejected_examples.append(raw_title)

            if language == "en" and passed == 0 and rejected_examples:
                log.info(
                    "Contoh judul Ajel English yang tidak lolos filter: %s",
                    " | ".join(rejected_examples)
                )

            log.info(
                "RSS %s berhasil: %s item mentah, %s berita sepak bola lolos",
                config["source"], len(items), passed
            )

        except Exception as error:
            log.exception(
                "RSS %s gagal diambil: %s", config["source"], error
            )

    if successful_feeds == 0:
        raise RuntimeError("Kedua RSS Ajel gagal diambil; news.json lama dipertahankan.")

    log.info(
        "RSS Ajel selesai: %s dari %s feed berhasil, %s berita lolos",
        successful_feeds, len(AJEL_RSS_FEEDS), len(collected)
    )
    return collected, successful_feeds



# ==========================================
# DEDUPLIKASI
# ==========================================

def filter_indonesian_articles(articles):
    """Batasi sumber publik ke artikel yang secara eksplisit berbahasa Indonesia."""
    return [article for article in articles if article.get("language") == "id"]


def normalize_title(title):
    text = normalize_text(title)
    # \w mempertahankan huruf Unicode, termasuk aksen.
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def multilingual_story_tokens(text):
    """Normalisasi kosakata umum ID/EN untuk mendeteksi artikel terjemahan."""
    translations = {
        "timnas": "team", "tim": "team", "nasional": "national", "arab": "saudi",
        "belgia": "belgium", "jelang": "ahead", "menghadapi": "against",
        "persiapan": "preparations", "persiapkan": "prepare",
        "lawan": "against", "latihan": "training", "berlatih": "training",
        "lanjutkan": "continues", "terus": "continues", "kembali": "returns",
        "menang": "win", "kalahkan": "beat", "mengalahkan": "beat",
        "imbang": "draw", "gol": "goal", "piala": "cup", "dunia": "world",
        "pertandingan": "match", "laga": "match", "klub": "club",
        "pemain": "player", "pelatih": "coach", "usai": "after",
        "setelah": "after", "terhadap": "against", "dari": "from",
        "untuk": "", "dengan": "with", "yang": "", "dan": "", "di": "",
        "ke": "", "the": "", "a": "", "an": "", "of": "", "in": "",
        "on": "", "to": "", "for": "", "and": "", "as": ""
    }
    tokens = set()
    for token in normalize_title(text).split():
        token = translations.get(token, token)
        if token and len(token) > 1:
            tokens.add(token)
    return tokens


def remove_similar_duplicates(articles, threshold=0.91,
                               content_overlap_threshold=0.50,
                               cross_language_threshold=0.48):
    """Deduplikasi normal dan terjemahan lintas bahasa secara konservatif."""
    unique = []
    for article in articles:
        current_title = normalize_title(article.get("title", ""))
        if not current_title:
            continue
        current_content = normalize_title(
            f"{article.get('title', '')} {article.get('summary', '')}"
        )
        current_tokens = {t for t in current_content.split() if len(t) > 2}
        duplicate = False

        for existing in unique:
            existing_title = normalize_title(existing.get("title", ""))
            title_similarity = difflib.SequenceMatcher(
                None, current_title, existing_title
            ).ratio()
            existing_content = normalize_title(
                f"{existing.get('title', '')} {existing.get('summary', '')}"
            )
            existing_tokens = {t for t in existing_content.split() if len(t) > 2}
            union = current_tokens | existing_tokens
            content_overlap = len(current_tokens & existing_tokens) / len(union) if union else 0.0

            same_language = (
                (article.get("language") or "") ==
                (existing.get("language") or "")
            )
            cross_language_match = False
            if not same_language:
                current_date = date_timestamp(article.get("published_at", ""))
                existing_date = date_timestamp(existing.get("published_at", ""))
                within_48_hours = (
                    current_date > 0 and existing_date > 0
                    and abs(current_date - existing_date) <= 48 * 60 * 60
                )
                current_bilingual = multilingual_story_tokens(
                    f"{article.get('title', '')} {article.get('summary', '')}"
                )
                existing_bilingual = multilingual_story_tokens(
                    f"{existing.get('title', '')} {existing.get('summary', '')}"
                )
                bilingual_union = current_bilingual | existing_bilingual
                bilingual_similarity = (
                    len(current_bilingual & existing_bilingual) / len(bilingual_union)
                    if bilingual_union else 0.0
                )
                title_current = multilingual_story_tokens(article.get("title", ""))
                title_existing = multilingual_story_tokens(existing.get("title", ""))
                title_union = title_current | title_existing
                bilingual_title_similarity = (
                    len(title_current & title_existing) / len(title_union)
                    if title_union else 0.0
                )
                cross_language_match = (
                    within_48_hours
                    and bilingual_similarity >= cross_language_threshold
                    and bilingual_title_similarity >= 0.45
                )

            # Untuk bahasa yang sama, kemiripan isi saja tidak cukup:
            # judul harus hampir identik agar preview laga berbeda tidak terhapus.
            same_language_duplicate = (
                same_language and (
                    title_similarity >= threshold
                    or content_overlap >= 0.88
                )
            )
            if same_language_duplicate or cross_language_match:
                duplicate = True
                log.info(
                    "Duplikat disaring (judul %.2f, konten %.2f, lintas bahasa=%s): %s",
                    title_similarity, content_overlap, cross_language_match,
                    article.get("title", "")
                )
                break
        if not duplicate:
            unique.append(article)
    return unique


# ==========================================
# PEMILIHAN BERITA BERIMBANG ANTAR KOMPETISI
# ==========================================

def is_european_football_article(article):
    """True jika judul/isi artikel menunjukkan sepak bola Eropa."""
    content = normalize_text(
        f"{article.get('title', '')} {article.get('summary', '')}"
    )
    return contains_any(content, EUROPEAN_FOOTBALL_KEYWORDS)


def select_balanced_news(articles, limit=MAX_NEWS):
    """
    Prioritaskan berita sepak bola Eropa untuk seluruh kuota 30 kartu.
    Semua berita Eropa yang lolos filter dipilih lebih dahulu berdasarkan
    waktu terbit terbaru. Sumber/kompetisi lain hanya mengisi slot tersisa
    jika jumlah berita Eropa kurang dari batas.
    """
    ordered = sorted(
        articles,
        key=lambda item: date_timestamp(item.get("published_at", "")),
        reverse=True
    )

    european = []
    other = []
    for article in ordered:
        (european if is_european_football_article(article) else other).append(article)

    selected = european[:limit]
    european_selected = len(selected)

    if len(selected) < limit:
        selected_ids = {
            article.get("id") or article.get("source_url")
            for article in selected
        }
        for article in other:
            article_id = article.get("id") or article.get("source_url")
            if article_id in selected_ids:
                continue
            selected.append(article)
            selected_ids.add(article_id)
            if len(selected) >= limit:
                break

    distribution = {}
    for article in selected:
        category = article.get("category") or "Berita Sepak Bola"
        distribution[category] = distribution.get(category, 0) + 1

    log.info(
        "Prioritas Eropa: %s berita Eropa dipilih dari %s kandidat; "
        "%s slot diisi berita non-Eropa. Distribusi: %s",
        european_selected, len(european),
        len(selected) - european_selected,
        json.dumps(distribution, ensure_ascii=False)
    )
    return selected


# ==========================================
# PENYIMPANAN JSON YANG AMAN
# ==========================================

def write_news_json(news, feeds_checked):
    output = {
        "site": "Football Pulse AI",
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "total": len(news),
        "sources_checked": feeds_checked,
        "articles": news
    }

    temp_file = OUTPUT_FILE.with_suffix(".json.tmp")
    temp_file.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )
    temp_file.replace(OUTPUT_FILE)

    log.info("========================================")
    log.info("FOOTBALL PULSE AI NEWS UPDATE - v6.9")
    log.info("Total berita: %s", len(news))
    log.info("Feed Ajel berbahasa Indonesia diperiksa: %s", feeds_checked)
    log.info("File tersimpan: %s", OUTPUT_FILE)
    log.info("========================================")


# ==========================================
# PROSES UTAMA
# ==========================================

def main():
    # API tetap mengambil edisi Indonesia karena section API telah divalidasi
    # untuk bahasa tersebut. RSS resmi menambah edisi Inggris dan Arab.
    api_articles = []
    api_feeds_checked = 0
    try:
        api_articles, api_feeds_checked = fetch_ajel_news()
    except Exception as error:
        log.exception("Pengambilan Ajel Wire API gagal: %s", error)

    try:
        rss_articles, rss_feeds_checked = fetch_ajel_rss_news()
    except Exception as rss_error:
        log.exception("Pengambilan Ajel RSS gagal: %s", rss_error)
        if not api_articles:
            log.error("API dan seluruh RSS gagal; news.json lama dipertahankan.")
            raise SystemExit(1)
        rss_articles, rss_feeds_checked = [], 0

    articles = api_articles + rss_articles
    feeds_checked = api_feeds_checked + rss_feeds_checked
    if not articles:
        log.error("Tidak ada berita Ajel yang berhasil diambil; news.json lama dipertahankan.")
        raise SystemExit(1)

    # Artikel Inggris/Arab hanya tampil setelah naskah editorial Indonesia
    # berhasil dibuat. Artikel mentah tidak ditampilkan sebagai kartu publik.
    unique_by_url = {}
    for article in articles:
        key = canonical_url(article.get("source_url", ""))
        if key and key not in unique_by_url:
            unique_by_url[key] = article

    news = list(unique_by_url.values())
    news.sort(
        key=lambda item: date_timestamp(item.get("published_at", "")),
        reverse=True
    )

    before_dedupe = len(news)
    news = remove_similar_duplicates(news)
    log.info("Duplikat judul/konten disaring: %s", before_dedupe - len(news))

    # Tidak ada batas usia berita. Batas 30 hanya jumlah berita di frontend.
    # Pemilihan berimbang memberi peluang liga/kompetisi lain tampil,
    # selama artikelnya memang tersedia dan lolos izin serta filter.
    news = select_balanced_news(news, MAX_NEWS)
    news = preserve_existing_editorials(news)
    news = prepare_editorial_drafts(news)
    news = add_fallback_images(news)
    write_news_json(news, feeds_checked)


if __name__ == "__main__":
    main()
