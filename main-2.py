import os
import re
import time
import html
import base64
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse, parse_qs

import requests

# ---------- ቅንብር (Settings) ----------
TOKEN = os.environ["BOT_TOKEN"]
CHANNEL = os.environ.get("CHANNEL", "@abubekrabdu_official")
START_DATE = os.environ["START_DATE"]  # ለምሳሌ 2026-10-19 (የመጀመሪያው ቀን)

SOURCES = ["shffaaaaa", "tratealcom", "Qetafelafanein", "RasaelAlquraan"]   # ከነዚህ ቻናሎች ተርጉሞ ይለጥፋል
CHECK_EVERY = 600                       # በየ 10 ደቂቃ ይፈትሻል

TZ = timezone(timedelta(hours=3))       # የኢትዮጵያ ሰዓት (UTC+3)
DAILY_TIMES = [(7, 0), (15, 0)]         # የቀን 2 ፖስት ሰዓት (7:00 AM እና 3:00 PM)
STORY_TIME = (21, 0)                    # ታሪክ: 9:00 PM (ማታ 3:00)
MIN_WORDS = int(os.environ.get("MIN_WORDS", "0"))        # ለምሳሌ 80 ካደረግህ ከ80 ቃል በታች ያሉ አይለጠፉም
MAX_WORDS = int(os.environ.get("MAX_WORDS", "100000"))   # ለምሳሌ 120
WINDOW_MIN = 5                          # ከሰዓቱ በኋላ እስከ 5 ደቂቃ ውስጥ ይለጥፋል

API = f"https://api.telegram.org/bot{TOKEN}"

# ---------- የእስላማዊ ይዘት ማጣሪያ ----------
ISLAMIC_WORDS = [
    "الله", "رسول", "محمد", "القرآن", "قرآن", "الإسلام", "الاسلام", "إسلام",
    "الصلاة", "صلاة", "السنة", "حديث", "النبي", "ﷺ", "صلى الله", "رحمه الله",
    "دعاء", "الجنة", "النار", "الإيمان", "إيمان", "التوحيد", "فقه", "تفسير",
    "سورة", "آية", "اللهم", "سبحان", "الصحابة", "الصحابي", "عبادة", "الصيام",
    "الزكاة", "الحج", "العمرة", "التقوى", "الدين", "المسلم", "المسلمين",
]
BLOCKED_OUTPUT = ["ኢየሱስ", "ክርስቶስ", "መስቀል", "ቤተ ክርስቲያን"]

# Google Translate «الله» ን ብዙ ጊዜ «እግዚአብሔር» ብሎ ይተረጉማል፤ ወደ «አላህ» እንቀይራለን
REPLACEMENTS = [
    ("እግዚአብሔርን", "አላህን"),
    ("እግዚአብሔር", "አላህ"),
    ("እግዚአብሄርን", "አላህን"),
    ("እግዚአብሄር", "አላህ"),
]


def clean_amharic(text):
    for a, b in REPLACEMENTS:
        text = text.replace(a, b)
    return text


def is_islamic(arabic_text):
    return any(w in arabic_text for w in ISLAMIC_WORDS)


def output_ok(amharic_text):
    return not any(b in amharic_text for b in BLOCKED_OUTPUT)


# ---------- የሌሎች ቻናሎች ማስታወቂያ እና ሊንኮች ----------
PROMO_MARKERS = [
    "t.me/addlist", "t.me/+", "whatsapp.com", "wa.me/", "instagram.com",
    "youtube.com", "youtu.be", "tiktok.com", "facebook.com",
]
URL_RE = re.compile(r"https?://\S+|t\.me/\S+|www\.\S+")
MENTION_RE = re.compile(r"@\w{4,}")


def is_promo(text):
    low = text.lower()
    return any(m in low for m in PROMO_MARKERS)


def strip_links(text):
    text = URL_RE.sub("", text)
    text = MENTION_RE.sub("", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ---------- ቴሌግራም መላክ ----------
def send(text):
    text = text.strip()
    while text:
        chunk = text[:4000]
        if len(text) > 4000:
            cut = chunk.rfind("\n")
            if cut > 1000:
                chunk = chunk[:cut]
        r = requests.post(
            f"{API}/sendMessage",
            data={"chat_id": CHANNEL, "text": chunk},
            timeout=30,
        )
        if not r.ok:
            print("send error:", r.status_code, r.text[:200])
            return False
        text = text[len(chunk):].strip()
        time.sleep(1.5)
    return True


# ---------- ትርጉም (ነፃ Google Translate) ----------
def split_text(text, limit=1500):
    parts, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > limit and cur:
            parts.append(cur)
            cur = ""
        cur += line + "\n"
    if cur.strip():
        parts.append(cur)
    return parts


_last_call = [0.0]


def _pace(gap=3):
    # በጥያቄዎች መካከል ቢያንስ gap ሰከንድ (429 ን ለመቀነስ)
    wait = gap - (time.time() - _last_call[0])
    if wait > 0:
        time.sleep(wait)
    _last_call[0] = time.time()


def _gtx(chunk):
    r = requests.get(
        "https://translate.googleapis.com/translate_a/single",
        params={"client": "gtx", "sl": "auto", "tl": "am", "dt": "t", "q": chunk},
        timeout=30,
    )
    r.raise_for_status()
    return "".join(p[0] for p in r.json()[0] if p[0])


def _chrome(chunk):
    r = requests.get(
        "https://clients5.google.com/translate_a/t",
        params={"client": "dict-chrome-ex", "sl": "auto", "tl": "am", "q": chunk},
        timeout=30,
    )
    r.raise_for_status()
    data = r.json()
    if isinstance(data, dict) and "sentences" in data:
        return "".join(x.get("trans", "") for x in data["sentences"])
    if isinstance(data, list) and data:
        first = data[0]
        return first[0] if isinstance(first, list) else str(first)
    raise ValueError("unexpected translate response")


TRANSLATE_PROMPT = (
    "ከዐረብኛ ወደ አማርኛ ተርጉም። ጽሑፉ የእስልምና ነው። "
    "«الله» ን «አላህ»፣ «النبي ﷺ» ን «ነቢዩ ﷺ» ብለህ ተርጉም። "
    "የቁርኣን አንቀጽ ከሆነ ትርጉሙን አማርኛ ጻፍ። "
    "ምንም ማብራሪያ ወይም መግቢያ አትጨምር፤ ትርጉሙን ብቻ መልስ።"
)


def _gemini_post(body):
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{GEMINI_MODEL}:generateContent"
    )
    for attempt in range(2):
        r = requests.post(
            url, headers={"x-goog-api-key": GEMINI_KEY}, json=body, timeout=60
        )
        if r.status_code == 429 and attempt == 0:
            time.sleep(8)   # በደቂቃ ገደብ ከሆነ አንድ ጊዜ እንደገና ይሞክራል
            continue
        break
    if not r.ok:
        # Google የሰጠውን ትክክለኛ ምክንያት በሎግ ለማሳየት
        raise RuntimeError(f"gemini {r.status_code}: {r.text[:300]}")
    return r.json()


def _gemini(chunk):
    body = {
        "system_instruction": {"parts": [{"text": TRANSLATE_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": chunk}]}],
    }
    cands = _gemini_post(body).get("candidates")
    if not cands:
        raise ValueError("gemini returned no answer")
    parts = (cands[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts).strip()


def translate_chunk(chunk):
    last_err = None
    # GEMINI_KEY ካለ መጀመሪያ እሱን፤ ካልሆነ ነጻ የ Google አገልግሎቶችን
    fns = ([_gemini] if GEMINI_KEY else []) + [_gtx, _chrome]
    for attempt in range(3):
        for fn in fns:
            try:
                _pace(6 if fn is _gemini else 3)
                out = fn(chunk)
                if out.strip():
                    print(f"translate ok via {fn.__name__}")
                    return out
            except Exception as e:
                last_err = e
                print(f"translate {fn.__name__} attempt {attempt + 1}: {str(e)[:300 if fn is _gemini else 60]}")
        time.sleep(15 * (attempt + 1))
    raise last_err or RuntimeError("translation failed")


def translate(text):
    return "".join(translate_chunk(c) for c in split_text(text)).strip()


# ---------- ከህዝብ ቻናል ፖስት ማምጣት ----------
def fetch_posts(channel):
    r = requests.get(
        f"https://t.me/s/{channel}",
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=30,
    )
    r.raise_for_status()
    posts = []
    for chunk in r.text.split("tgme_widget_message_wrap")[1:]:
        m_id = re.search(r'data-post="[^/]+/(\d+)"', chunk)
        m_tx = re.search(
            r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>',
            chunk,
            re.S,
        )
        if not m_id or not m_tx:
            continue
        raw = re.sub(r"<br\s*/?>", "\n", m_tx.group(1))
        raw = re.sub(r"<[^>]+>", "", raw)
        posts.append((int(m_id.group(1)), html.unescape(raw).strip()))
    return posts


last_seen = {}
fail_count = {}


def translator_loop():
    while True:
        for ch in SOURCES:
            try:
                posts = fetch_posts(ch)
                print(f"{ch}: fetched {len(posts)} posts, last_seen={last_seen.get(ch)}")
                if ch not in last_seen:
                    # የመጀመሪያ ጊዜ: የድሮ ፖስቶችን አይለጥፍም፣ ከአሁን በኋላ ያሉትን ብቻ
                    last_seen[ch] = max([p[0] for p in posts], default=0)
                    print(f"{ch}: baseline {last_seen[ch]}")
                    continue
                new = sorted(p for p in posts if p[0] > last_seen[ch])
                for pid, text in new:
                    if is_promo(text):
                        last_seen[ch] = pid
                        print(f"{ch}#{pid}: skipped (promo/link to other channels)")
                        continue
                    text = strip_links(text)
                    if len(text) < 30:
                        last_seen[ch] = pid
                        print(f"{ch}#{pid}: skipped (too short)")
                        continue
                    if not is_islamic(text):
                        last_seen[ch] = pid
                        print(f"{ch}#{pid}: skipped (not islamic by filter)")
                        continue
                    try:
                        am = clean_amharic(translate(text))
                    except Exception as e:
                        n = fail_count.get((ch, pid), 0) + 1
                        fail_count[(ch, pid)] = n
                        print(f"{ch}#{pid}: translate failed ({n}/3): {str(e)[:60]}")
                        if n >= 3:
                            last_seen[ch] = pid  # ከ3 ሙከራ በኋላ ይዘለላል
                            continue
                        break  # በሚቀጥለው ዙር እንደገና ይሞክራል
                    last_seen[ch] = pid
                    if am and output_ok(am):
                        ok = send(am)
                        print(f"{ch}#{pid}: translated and sent={ok}")
                    else:
                        print(f"{ch}#{pid}: skipped (blocked words in translation)")
            except Exception as e:
                print("translator error:", ch, str(e)[:100])
        time.sleep(CHECK_EVERY)


# ---------- የተዘጋጁ ፖስቶች (posts.txt እና story.txt) ----------
def load_blocks(path):
    try:
        with open(path, encoding="utf-8") as f:
            lines = [l for l in f.read().splitlines() if not l.startswith("#")]
    except FileNotFoundError:
        return []
    blocks = re.split(r"\n\s*====+\s*\n", "\n".join(lines))
    return [b.strip() for b in blocks if b.strip()]


LINK_LINE = re.compile(r"^\W*(https?://)?t\.me/\S*\W*$")
SEP_LINE = re.compile(r"^\s*[—–]{3,}\S*\s*$|^\s*={4,}\s*$|^\s*💕{3}\s*$")


def load_daily(path):
    """posts.txt: ከቴሌግራም ቻናል በቀጥታ copy የተደረገ ጽሑፍም ይቀበላል።
    በ t.me ሊንክ መስመር፣ በ ==== ወይም በ ——— መስመር ፖስቶችን ይለያል፤ ሊንኮችን ያስወግዳል።"""
    try:
        with open(path, encoding="utf-8") as f:
            raw = f.read()
    except FileNotFoundError:
        return []
    blocks, cur = [], []

    def flush():
        text = "\n".join(cur).strip()
        cur.clear()
        if not text:
            return
        parts = [text]
        if len(text) > 1200 and "\n---\n" not in text:
            parts, buf = [], ""
            for para in text.split("\n\n"):
                if buf and len(buf) + len(para) > 800:
                    parts.append(buf.strip())
                    buf = ""
                buf += para + "\n\n"
            if buf.strip():
                parts.append(buf.strip())
        for p in parts:
            if MIN_WORDS <= len(p.split()) <= MAX_WORDS:
                blocks.append(p)

    for line in raw.splitlines():
        if line.startswith("#"):
            continue
        if LINK_LINE.match(line) or SEP_LINE.match(line):
            flush()
            continue
        cur.append(line)
    flush()
    return blocks


def prepare_daily(text):
    """አማርኛ ብቻ ይለጥፋል።
    አረብኛ + --- + አማርኛ ከተጻፈ አማርኛውን ብቻ ይወስዳል፤
    አረብኛ ብቻ ከሆነ ራሱ ተርጉሞ አማርኛውን ብቻ ይለጥፋል።"""
    if "\n---\n" in text:
        return text.split("\n---\n", 1)[1].strip()
    # አማርኛ ፊደል ካለው አስቀድሞ አማርኛ ነው
    if re.search(r"[\u1200-\u137F]", text):
        return text
    try:
        am = clean_amharic(translate(text))
        if am and output_ok(am):
            return am
    except Exception as e:
        print("daily translate error:", e)
    return None


DECO = "✿°•┈┈┈••ৡ❀ৡ•┈┈┈•°✿"
DECO_RE = re.compile(r"✿°•┈+••ৡ❀ৡ•┈+•°✿")


def load_story(path):
    """story.txt: ከቴሌግራም በቀጥታ copy የተደረገ ታሪክ ይቀበላል (በ ✿°•┈┈┈••ৡ❀ৡ•┈┈┈•°✿ መስመር የተከበበ)።
    እያንዳንዱ ክፍል አንድ ፖስት ይሆናል። ያለዚህ ምልክት ከሆነ በ ==== መስመር ይለያል።"""
    try:
        with open(path, encoding="utf-8") as f:
            raw = "\n".join(l for l in f.read().splitlines() if not l.startswith("#"))
    except FileNotFoundError:
        return []
    if DECO_RE.search(raw):
        parts = [p.strip() for p in DECO_RE.split(raw)]
        return [f"{DECO}\n{p}\n{DECO}" for p in parts if p]
    return load_blocks(path)


def scheduler_loop():
    start = datetime.strptime(START_DATE, "%Y-%m-%d").date()
    done = set()
    while True:
        try:
            now = datetime.now(TZ)
            day = (now.date() - start).days
            if day >= 0:
                posts = load_daily("posts.txt")
                story = load_story("story.txt")
                slots = [(f"p{i}", t) for i, t in enumerate(DAILY_TIMES)]
                slots.append(("story", STORY_TIME))
                for name, (h, m) in slots:
                    key = (now.date(), name)
                    target = now.replace(hour=h, minute=m, second=0, microsecond=0)
                    late = (now - target).total_seconds()
                    if key in done or not (0 <= late < WINDOW_MIN * 60):
                        continue
                    done.add(key)
                    if name == "story":
                        if day < len(story):
                            send(story[day])
                    else:
                        idx = day * len(DAILY_TIMES) + int(name[1:])
                        if idx < len(posts):
                            msg = prepare_daily(posts[idx])
                            if msg:
                                send(msg)
        except Exception as e:
            print("scheduler error:", e)
        time.sleep(30)


# ---------- ጥያቄና መልስ (ሰዎች ለቦቱ በግል ሲጠይቁ) ----------
GEMINI_KEY = os.environ.get("GEMINI_KEY", "")
# ሞዴሉ ከተቀየረ በ Google AI Studio የአሁኑን ስም ይመልከቱ፤ በ Render ላይ GEMINI_MODEL ብለህ መቀየር ትችላለህ
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
# QA_SEARCH = 0 ካደረግህ የ Gemini የ Google ፍለጋ መሣሪያ ይጠፋል (ኮታ ችግር ካመጣ)
QA_SEARCH = os.environ.get("QA_SEARCH", "1") != "0"
# QA_SOURCES = 0 ካደረግህ ከ IslamQA ምንጭ ማምጣት ይጠፋል
QA_SOURCES = os.environ.get("QA_SOURCES", "1") != "0"
QA_DAILY_LIMIT = 20       # አንድ ሰው በቀን ከፍተኛ ጥያቄ
QA_MIN_GAP = 15           # በሁለት ጥያቄ መካከል ቢያንስ ሰከንድ

QA_PROMO = (
    "\n\n📢 ለተጨማሪ ጠቃሚ እውቀቶች ቻናላችንን ይቀላቀሉ፦\n"
    "https://t.me/" + CHANNEL.lstrip("@")
)QA_DISCLAIMER = "\n\n⚠️ ይህ በ AI የተሰጠ መልስ ነው። ለዝርዝር ጉዳይ ዓሊም ያማክሩ።\n\n📢 ለተጨማሪ ጠቃሚ እውቀት ይህን ቻናል ይቀላቀሉ፦\nhttps://t.me/abubekrabdu_official"
QA_WELCOME = "ሰላም! ስለ እስልምና ጥያቄዎን ይጠይቁ፤ በአማርኛ እመልሳለሁ። ምንጭ ሲገኝ ሊንኩን እሰጣለሁ።"

QA_CHAT_RULE = (
    " ጥያቄው ስለ እስልምና ካልሆነ (ሰላምታ፣ ስለ አንተ፣ ወዘተ) መልስህን በ [[CHAT]] ጀምር፣ "
    "ከዚያ በአጭሩ መልስና ስለ እስልምና ጥያቄ ብቻ እንደምትመልስ ጨምር። "
    "ስለ እስልምና ከሆነ [[CHAT]] አትጻፍ።"
)
QA_PROMPT = (
    "አንተ ስለ እስልምና ጥያቄዎችን የምትመልስ ረዳት ነህ። "
    "መልስ ከመስጠትህ በፊት ሁልጊዜ በድር ላይ ፈልግ። "
    "በተለይ ከታማኝ የዓሊሞች ምንጮች ፈልግ፦ ኢብን ባዝ (binbaz.org.sa)፣ "
    "ኢብን ዑሰይሚን (ibnothaimeen.com)፣ ኢብን ተይሚያ (መጅሙዑል ፈታዋ)፣ "
    "እና islamqa.info። "
    "በአማርኛ መልስ፤ መልስህ አጭር እና ግልጽ ይሁን። "
    "የተጠቀምክበትን ዓሊም ስም ጥቀስ፤ አስፈላጊ ከሆነ ዋናውን የዐረብኛ ጽሑፍ አሳይ። "
    "ዓሊሞች የተለያየ አስተያየት ካላቸው ሁሉንም ጥቀስ። "
    "ምንጭ ካላገኘህ ወይም እርግጠኛ ካልሆንክ 'አላገኘሁም' በል፤ ከራስህ አትፍጠር። "
    "ስለ ፍቺ፣ ውርስ፣ ወይም ሌላ ከባድ የግል ጉዳይ ከተጠየቅክ አጠቃላይ መረጃ ብቻ ስጥና "
    "በአካል ዓሊም እንዲያማክሩ ንገራቸው።"
) + QA_CHAT_RULE
QA_PROMPT_NO_SEARCH = (
    "አንተ ስለ እስልምና ጥያቄዎችን የምትመልስ ረዳት ነህ። አሁን የድር ፍለጋ የለህም። "
    "በአማርኛ አጭር እና ግልጽ መልስ ስጥ፤ ሰፊ ስምምነት ያለባቸውን መሠረታዊ ጉዳዮች ብቻ መልስ። "
    "ዓሊም ወይም መጽሐፍ ስም እርግጠኛ ካልሆንክ አትጥቀስ፤ ከራስህ አትፍጠር። "
    "እርግጠኛ ካልሆንክ 'አላገኘሁም፤ ዓሊም ያማክሩ' በል። "
    "ስለ ፍቺ፣ ውርስ፣ ወይም ሌላ ከባድ የግል ጉዳይ በአካል ዓሊም እንዲያማክሩ ንገራቸው።"
) + QA_CHAT_RULE
QA_CLASSIFY_PROMPT = (
    "የተጠቃሚውን መልእክት ተመልከት። ስለ እስልምና ሃይማኖታዊ ጉዳይ "
    "(ፊቅህ፣ ዐቂዳ፣ ሐዲስ፣ ቁርኣን፣ አምልኮ፣ ሥነ ምግባር) ጥያቄ ከሆነ "
    "ለ islamqa.info የሚሆኑ 3-6 የዐረብኛ የፍለጋ ቃላትን ብቻ ጻፍ። "
    "ሰላምታ፣ ስለ አንተ፣ ወይም ከእስልምና ጋር ያልተያያዘ ከሆነ በትክክል CHAT ብቻ ጻፍ። "
    "ሌላ ምንም አትጨምር።"
)
QA_PROMPT_SOURCES = (
    "ከዚህ በታች ከ islamqa.info የተወሰዱ ምንጮች ተሰጥተሃል። ተጠቃሚውን በአማርኛ መልስ፤ "
    "መልስህ ከነዚህ ምንጮች ብቻ መሆን አለበት፣ ከራስህ አትጨምር። "
    "መልሱን አጭርና ግልጽ አድርግ፤ የዓሊሙን ስም ምንጩ ውስጥ ካለ ጥቀስ፣ "
    "ዓሊሞች የተለያየ አስተያየት ካላቸው ሁሉንም ጥቀስ። "
    "ምንጮቹ ጥያቄውን የማይመልሱ ከሆነ 'በምንጮቹ ውስጥ መልስ አላገኘሁም፤ ዓሊም ያማክሩ' ብለህ መልስ። "
    "ስለ ፍቺ፣ ውርስ ወይም ከባድ የግል ጉዳይ በአካል ዓሊም እንዲያማክሩ ንገራቸው።"
)

qa_hits = {}
qa_slots = threading.Semaphore(3)

UA = {"User-Agent": "Mozilla/5.0"}
ISLAMQA = "https://islamqa.info"


def _gemini_text(system, user):
    body = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
    }
    cands = _gemini_post(body).get("candidates")
    if not cands:
        raise ValueError("gemini returned no answer")
    parts = (cands[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts).strip()


def islamqa_search(query):
    r = requests.get(
        f"{ISLAMQA}/ar/search", params={"q": query}, headers=UA, timeout=30
    )
    r.raise_for_status()
    ids = []
    for m in re.finditer(r"/ar/answers/(\d+)", r.text):
        if m.group(1) not in ids:
            ids.append(m.group(1))
    return ids[:3]


def islamqa_fetch(aid):
    r = requests.get(f"{ISLAMQA}/ar/answers/{aid}", headers=UA, timeout=30)
    r.raise_for_status()
    t = re.sub(r"(?is)<(script|style|nav|header|footer|noscript)\b.*?</\1>", " ", r.text)
    t = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h[1-6]>|</div>", "\n", t)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    t = re.sub(r"[ \t\u00a0]+", " ", t)
    t = re.sub(r"\n\s*\n+", "\n\n", t).strip()
    i = t.find("السؤال")
    if i != -1:
        t = t[i:]
    return t[:3500]


def ask_gemini(question):
    prompt = QA_PROMPT if QA_SEARCH else QA_PROMPT_NO_SEARCH
    body = {
        "system_instruction": {"parts": [{"text": prompt}]},
        "contents": [{"role": "user", "parts": [{"text": question}]}],
    }
    if QA_SEARCH:
        body["tools"] = [{"google_search": {}}]   # Gemini ራሱ በ Google ላይ እንዲፈልግ
    data = _gemini_post(body)
    cand = data["candidates"][0]
    text = "".join(p.get("text", "") for p in cand["content"]["parts"]).strip()
    if not text:
        raise ValueError("empty answer")
    chunks = cand.get("groundingMetadata", {}).get("groundingChunks", [])
    links, seen = [], set()
    for c in chunks:
        web = c.get("web", {})
        title, uri = web.get("title"), web.get("uri")
        if title and title not in seen:
            seen.add(title)
            links.append(f"• {title}\n{uri}" if uri else f"• {title}")
        if len(links) >= 3:
            break
    if links:
        text += "\n\nምንጮች፦\n" + "\n".join(links)
    return text


def answer_question(question):
    """መጀመሪያ ከ IslamQA ምንጭ ለማምጣት ይሞክራል፤ ካልተሳካ ወደ ተራ የ Gemini መልስ ይመለሳል።"""
    if QA_SOURCES:
        try:
            q = _gemini_text(QA_CLASSIFY_PROMPT, question).strip().splitlines()[0][:100]
            if q.upper().startswith("CHAT"):
                return ask_gemini(question)
            docs = []
            for aid in islamqa_search(q)[:2]:
                try:
                    txt = islamqa_fetch(aid)
                    if len(txt) > 200:
                        docs.append((aid, txt))
                except Exception as e:
                    print("qa sources fetch error:", aid, str(e)[:80])
            if docs:
                src = "\n\n".join(
                    f"[ምንጭ {n}: islamqa.info/ar/answers/{aid}]\n{txt}"
                    for n, (aid, txt) in enumerate(docs, 1)
                )
                text = _gemini_text(
                    QA_PROMPT_SOURCES, f"ጥያቄ: {question}\n\nምንጮች:\n{src}"
                )
                if text:
                    if "አላገኘሁም" not in text:
                        text += "\n\nምንጮች (IslamQA)፦\n" + "\n".join(
                            f"• {ISLAMQA}/ar/answers/{aid}" for aid, _ in docs
                        )
                    print(f"qa sources: used {len(docs)} source(s), query: {q}")
                    return text
            print("qa sources: nothing usable, query:", q)
        except Exception as e:
            print("qa sources error:", str(e)[:300])
    return ask_gemini(question)


def send_to(chat_id, text):
    r = requests.post(
        f"{API}/sendMessage",
        data={"chat_id": chat_id, "text": text, "disable_web_page_preview": "true"},
        timeout=30,
    )
    if not r.ok:
        print("qa send error:", r.status_code, r.text[:150])
    return r.ok


def qa_allowed(uid):
    now = time.time()
    hits = [t for t in qa_hits.get(uid, []) if now - t < 86400]
    if hits and now - hits[-1] < QA_MIN_GAP:
        return False, "እባክዎ ጥቂት ሰከንድ ቆይተው እንደገና ይጠይቁ።"
    if len(hits) >= QA_DAILY_LIMIT:
        return False, "ዛሬ የሚፈቀደውን የጥያቄ ብዛት ጨርሰዋል፤ ነገ ይቀጥሉ።"
    hits.append(now)
    qa_hits[uid] = hits
    return True, ""


def qa_source_test(chat_id, query):
    """የራስህ ሙከራ: /source ጥያቄ — ምንጭ ፍለጋው ከ Render እንደሚሠራ ያሳያል"""
    try:
        routed = _gemini_text(QA_ROUTER_PROMPT, query).strip()
        kw = routed.split(":", 1)[1].strip() if routed.lower().startswith("search:") else query
        urls, notes = find_sources(kw)
        lines = [f"ቁልፍ ቃላት: {kw}"] + notes + [f"ገጾች: {len(urls)}"]
        for u in urls:
            try:
                lines.append(f"{len(fetch_page_text(u))} ፊደል | {u}")
            except Exception as e:
                lines.append(f"ስህተት {str(e)[:50]} | {u}")
        send_to(chat_id, "\n".join(lines))
    except Exception as e:
        send_to(chat_id, f"ስህተት: {str(e)[:300]}")


def qa_handle(msg):
    try:
        chat_id = msg["chat"]["id"]
        uid = (msg.get("from") or {}).get("id", chat_id)
        text = (msg.get("text") or "").strip()
        if not text:
            return
        if text.startswith("/start"):
            send_to(chat_id, QA_WELCOME + QA_PROMO)
            return
        if text.startswith("/"):
            return
        if len(text) > 1000:
            send_to(chat_id, "ጥያቄው በጣም ረጅም ነው፤ እባክዎ አሳጥረው ይጠይቁ።")
            return
        ok, why = qa_allowed(uid)
        if not ok:
            send_to(chat_id, why)
            return
        requests.post(
            f"{API}/sendChatAction",
            data={"chat_id": chat_id, "action": "typing"},
            timeout=15,
        )
        with qa_slots:
            try:
                answer = answer_question(text)
            except Exception as e:
                print("qa gemini error:", str(e)[:400])
                send_to(chat_id, "ይቅርታ፣ አሁን መልስ መስጠት አልቻልኩም። ቆይተው ይሞክሩ።")
                return
        is_chat = "[[CHAT]]" in answer
        answer = answer.replace("[[CHAT]]", "").strip()
        tail = "" if is_chat else QA_DISCLAIMER
        send_to(chat_id, answer[:3500] + tail + QA_PROMO)
        print("qa: answered one question")
    except Exception as e:
        print("qa handle error:", str(e)[:100])


def qa_loop():
    if not GEMINI_KEY:
        print("qa: disabled (GEMINI_KEY is not set)")
        return
    try:
        requests.post(f"{API}/deleteWebhook", timeout=30)
    except Exception:
        pass
    print("qa: started, model =", GEMINI_MODEL, "| sources =", QA_SOURCES)
    offset = None
    while True:
        try:
            params = {"timeout": 50, "allowed_updates": '["message"]'}
            if offset:
                params["offset"] = offset
            r = requests.get(f"{API}/getUpdates", params=params, timeout=65)
            if r.status_code == 409:
                print("qa: 409 conflict (another program uses this bot token)")
                time.sleep(30)
                continue
            r.raise_for_status()
            for upd in r.json().get("result", []):
                offset = upd["update_id"] + 1
                msg = upd.get("message")
                if msg and (msg.get("chat") or {}).get("type") == "private":
                    threading.Thread(target=qa_handle, args=(msg,), daemon=True).start()
        except Exception as e:
            print("qa loop error:", str(e)[:100])
            time.sleep(5)


# ---------- Render እንዳይተኛ ትንሽ ሰርቨር ----------
class Ping(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def do_HEAD(self):
        # UptimeRobot (ነጻ እቅድ) HEAD ጥያቄ ይልካል
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


def main():
    threading.Thread(target=translator_loop, daemon=True).start()
    threading.Thread(target=scheduler_loop, daemon=True).start()
    threading.Thread(target=qa_loop, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", 10000))), Ping).serve_forever()


if __name__ == "__main__":
    main()
