"""Automated Physical AI news generator with RSS/Atom pre-check and 4-stage model fallback."""

from __future__ import annotations

import argparse
import html as html_lib
import json
import os
import random
import re
import signal
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Iterator, Literal
from urllib.parse import urlparse

import requests
from pydantic import BaseModel, Field, ValidationError, field_validator

ROOT_DIR = Path(__file__).resolve().parent.parent
REPORTED_PATH = ROOT_DIR / "data" / "reported_news.json"
INDEX_DATA_PATH = ROOT_DIR / "data" / "news_index.json"
TOPIC_TAGS_PATH = ROOT_DIR / "data" / "topic_tags.json"

DEFAULT_TRIAGE_MODEL = "gemini-3.5-flash-lite"
DEFAULT_DRAFT_MODEL_CHAIN: tuple[str, ...] = (
    "gemma-4-31b-it",
    "gemini-4-hydrogen",
    "gemini-helium",
    "gemini-3.8-flash",
)
TRIAGE_CHUNK_SIZE = 80
DRAFT_MEGA_BATCH_SIZE = 35
DRAFT_GEMMA_BATCH_SIZE = 3
MIN_CALL_INTERVAL_SECONDS = 13.0
GEMMA_BACKFILL_CALL_INTERVAL_SECONDS = 65.0
RETENTION_DAYS = 14
MAX_RUN_SECONDS = 780

_LAST_MODEL_CALL_AT: dict[str, float] = {}

ATOM_NS = "{http://www.w3.org/2005/Atom}"
HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; SentryRadarBot/1.0; +https://sentryradar.github.io/)",
    "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
}
BROWSER_RSS_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,ko;q=0.8",
}


def _fetch_rss_with_retry(url: str, timeout: int = 10) -> requests.Response:
    """Fetch an RSS/Atom feed, retrying 403/429/503 with a standard browser User-Agent."""
    resp = requests.get(url, headers=HTTP_HEADERS, timeout=timeout)
    for wait_sec in (2.0, 5.0):
        if resp.status_code not in (403, 429, 503):
            break
        time.sleep(wait_sec)
        resp = requests.get(url, headers=BROWSER_RSS_HEADERS, timeout=timeout)
    return resp

AllowedDomain = Literal[
    "휴머노이드",
    "자율주행",
    "산업로보틱스",
    "월드모델",
    "무인이동체",
]

TIER1_OFFICIAL_DOMAINS: tuple[str, ...] = (
    "bostondynamics.com",
    "figure.ai",
    "agilityrobotics.com",
    "1x.tech",
    "unitree.com",
    "apptronik.com",
    "sanctuary.ai",
    "fftai.com",
    "agibot.com",
    "ubtrobot.com",
    "neura-robotics.com",
    "rainbow-robotics.com",
    "arobot4u.com",
    "tesla.com",
    "waymo.com",
    "zoox.com",
    "wayve.ai",
    "apollo.auto",
    "pony.ai",
    "weride.ai",
    "aurora.tech",
    "mobileye.com",
    "nuro.ai",
    "momenta.ai",
    "waabi.ai",
    "autoa2z.co.kr",
    "rideflux.com",
    "42dot.ai",
    "nvidia.com",
    "nvidianews.nvidia.com",
    "blogs.nvidia.com",
    "physicalintelligence.company",
    "worldlabs.ai",
    "skild.ai",
    "fieldai.com",
    "abb.com",
    "fanuc.co.jp",
    "kuka.com",
    "yaskawa.com",
    "universal-robots.com",
    "symbotic.com",
    "intrinsic.ai",
    "dexterity.ai",
    "hyundai.com",
    "doosanrobotics.com",
    "hd-hyundairobotics.com",
    "neuromeka.com",
    "twinny.ai",
    "dji.com",
    "skydio.com",
    "flyzipline.com",
    "wing.com",
    "jobyaviation.com",
    "archer.com",
    "anduril.com",
    "shield.ai",
    "pabloair.com",
    "nearthlab.com",
    "avikus.ai",
    "deepmind.google",
    "blog.google",
    "openai.com",
    "ai.meta.com",
    "about.fb.com",
    "microsoft.com",
    "blogs.microsoft.com",
    "aboutamazon.com",
    "naverlabs.com",
    "nhtsa.gov",
    "faa.gov",
)

TIER2_WIRE_DOMAINS: tuple[str, ...] = (
    "reuters.com",
    "bloomberg.com",
    "wsj.com",
    "ft.com",
    "apnews.com",
    "afp.com",
    "yna.co.kr",
    "nikkei.com",
)

TIER3_MEDIA_DOMAINS: tuple[str, ...] = (
    "theguardian.com",
    "theinformation.com",
    "techcrunch.com",
    "theverge.com",
    "cnbc.com",
    "arstechnica.com",
    "wired.com",
    "technologyreview.com",
    "spectrum.ieee.org",
    "therobotreport.com",
    "dronedj.com",
    "irobotnews.com",
    "techxplore.com",
    "nhk.or.jp",
    "lemonde.fr",
    "36kr.com",
    "jiqizhixin.com",
    "qbitai.com",
    "zdnet.co.kr",
    "etnews.com",
    "hankyung.com",
    "mk.co.kr",
    "bbc.com",
    "bbc.co.uk",
    "feeds.bbci.co.uk",
    "cnn.com",
    "edition.cnn.com",
    "npr.org",
    "pbs.org",
    "news.kbs.co.kr",
    "kbs.co.kr",
    "dw.com",
    "france24.com",
    "tagesschau.de",
    "cbc.ca",
    "abc.net.au",
    "scmp.com",
    "news.rthk.hk",
    "rthk.hk",
    "caixin.com",
    "caixinglobal.com",
    "economictimes.indiatimes.com",
    "livemint.com",
)

ALLOWED_SOURCE_DOMAINS: tuple[str, ...] = (
    TIER1_OFFICIAL_DOMAINS + TIER2_WIRE_DOMAINS + TIER3_MEDIA_DOMAINS
)

TIER1_OFFICIAL_MARKERS: tuple[str, ...] = (
    "boston dynamics", "figure ai", "agility robotics", "unitree", "1x technologies",
    "apptronik", "sanctuary ai", "fourier", "agibot", "ubtech", "neura robotics",
    "레인보우로보틱스", "rainbow robotics", "에이로봇",
    "tesla", "waymo", "zoox", "wayve", "baidu apollo", "pony.ai", "weride",
    "aurora innovation", "mobileye", "nuro", "momenta", "waabi",
    "오토노머스에이투지", "라이드플럭스", "포티투닷", "42dot",
    "nvidia", "physical intelligence", "world labs", "skild ai", "field ai", "dyna robotics",
    "abb robotics", "fanuc", "kuka", "yaskawa", "universal robots", "symbotic",
    "intrinsic", "dexterity", "hyundai", "현대자동차그룹", "두산로보틱스", "hd현대로보틱스",
    "뉴로메카", "트위니", "dji", "skydio", "zipline", "wing", "joby aviation",
    "archer aviation", "anduril", "shield ai", "파블로항공", "니어스랩", "아비커스",
    "google deepmind", "openai", "meta fair", "microsoft", "amazon robotics",
    "naver labs", "네이버랩스", "nhtsa", "faa",
)

TIER2_WIRE_MARKERS: tuple[str, ...] = (
    "reuters",
    "bloomberg",
    "wall street journal",
    "wsj",
    "financial times",
    "ap news",
    "associated press",
    "afp",
    "agence france-presse",
    "연합뉴스",
    "yonhap",
    "nikkei",
)

TIER3_MEDIA_MARKERS: tuple[str, ...] = (
    "the information",
    "techcrunch",
    "the verge",
    "wired",
    "mit technology review",
    "ars technica",
    "cnbc",
    "the guardian",
    "ieee spectrum",
    "robot report",
    "dronedj",
    "로봇신문",
    "irobotnews",
    "techxplore",
    "nhk",
    "le monde",
    "36kr",
    "机器之心",
    "jiqizhixin",
    "量子位",
    "qbitai",
    "zdnet",
    "전자신문",
    "etnews",
    "한국경제",
    "hankyung",
    "매일경제",
    "maeil business",
    "bbc",
    "cnn",
    "npr",
    "pbs",
    "kbs",
    "dw.com",
    "deutsche welle",
    "france 24",
    "france24",
    "tagesschau",
    "cbc",
    "abc news",
    "scmp",
    "south china morning post",
    "rthk",
    "caixin",
    "财新",
    "economic times",
    "economictimes.indiatimes.com",
    "livemint",
    "livemint.com",
)

FOREIGN_EDITION_SUBDOMAIN_PREFIXES: tuple[str, ...] = (
    "cn.", "jp.", "kr.", "zh.", "ar.", "es.", "ru.", "tw.", "hk.", "fr.", "sp.",
)
FOREIGN_EDITION_PATH_MARKERS: tuple[str, ...] = (
    "/zhongwen", "/korean", "/japanese", "/mundo", "/arabic", "/chinese", "/persian", "/hindi", "/russian",
)
FOREIGN_TRANSLATED_OUTLET_ALIASES: tuple[str, ...] = (
    "韓聯社", "韩联社", "路透社", "ロイター", "彭博", "ブルームバーグ", "华尔街日报", "金融时报", "ft中文网", "ftchinese",
)
WESTERN_GLOBAL_DOMAINS: tuple[str, ...] = (
    "reuters.com", "bloomberg.com", "wsj.com", "ft.com", "cnbc.com", "bbc.com", "bbc.co.uk",
    "cnn.com", "npr.org", "pbs.org", "dw.com", "france24.com", "theguardian.com",
    "techcrunch.com", "theverge.com", "wired.com",
)


def is_foreign_edition_source(url: str, source_name: str, publisher_url: str = "") -> bool:
    raw_name = str(source_name or "")
    lowered_name = raw_name.lower()
    if any(alias.lower() in lowered_name for alias in FOREIGN_TRANSLATED_OUTLET_ALIASES):
        return True
    if "yonhap" in lowered_name:
        return True
    for candidate_url in (publisher_url, url):
        if not candidate_url:
            continue
        parsed = urlparse(str(candidate_url))
        host = parsed.netloc.lower()
        path = parsed.path.lower()
        if "ftchinese.com" in host:
            return True
        if host.endswith("yna.co.kr") and host not in ("www.yna.co.kr", "yna.co.kr"):
            return True
        if any(host == dom or host.endswith(f".{dom}") for dom in WESTERN_GLOBAL_DOMAINS):
            if any(host.startswith(prefix) for prefix in FOREIGN_EDITION_SUBDOMAIN_PREFIXES):
                return True
            if any(marker in path for marker in FOREIGN_EDITION_PATH_MARKERS):
                return True
    return False


OFFICIAL_COMPANY_NAME_RULES: tuple[tuple[str, str], ...] = (
    (r"(?<![A-Za-z])(?:Nvidia|nVidia)(?![A-Za-z])", "NVIDIA"),
    (r"(?<![A-Za-z])ARM\s+Holdings(?![A-Za-z])", "Arm"),
    (r"(?<![A-Za-z])ARM(?![A-Za-z])", "Arm"),
    (r"(?<![A-Za-z])Open\s+AI(?![A-Za-z])", "OpenAI"),
    (r"(?<![A-Za-z])Deepseek(?![A-Za-z])", "DeepSeek"),
    (r"씨어스테크놀로지", "씨어스"),
    (r"현대차그룹", "현대자동차그룹"),
    (r"(?<![A-Za-z])Lunit(?![A-Za-z])", "루닛"),
    (r"(?<![A-Za-z])(?:VUNO|Vuno)(?![A-Za-z])", "뷰노"),
    (r"(?<![A-Za-z])AITRICS(?![A-Za-z])", "에이아이트릭스"),
    (r"(?<![A-Za-z])Sky\s*Labs(?![A-Za-z])", "스카이랩스"),
    (r"(?<![A-Za-z])Fanuc(?![A-Za-z])", "FANUC"),
    (r"(?<![A-Za-z])Kuka(?![A-Za-z])", "KUKA"),
    (r"(?<![A-Za-z])(?:Ubtech|UBTech)(?![A-Za-z])", "UBTECH"),
    (r"(?<![A-Za-z])Dji(?![A-Za-z])", "DJI"),
    (r"(?<![A-Za-z])Viz\s+AI(?![A-Za-z])", "Viz.ai"),
    (r"(?<![A-Za-z])Qure\s+AI(?![A-Za-z])", "Qure.ai"),
    (r"(?<![A-Za-z])Pony\s+AI(?![A-Za-z])", "Pony.ai"),
    (r"(?<![A-Za-z])Path\s+AI(?![A-Za-z])", "PathAI"),
    (r"(?<![A-Za-z])Concert\s+AI(?![A-Za-z])", "ConcertAI"),
    (r"(?<![A-Za-z])Heartflow(?![A-Za-z])", "HeartFlow"),
    (r"(?<![A-Za-z])Schrodinger(?![A-Za-z])", "Schrödinger"),
    (r"(?<![A-Za-z])Generate\s+Biomedicines(?![A-Za-z])", "Generate:Biomedicines"),
    (r"(?<![A-Za-z])InSilico\s+Medicine(?![A-Za-z])", "Insilico Medicine"),
)


def normalize_official_company_names(text: str) -> str:
    """Enforce official canonical company names across generated Korean copy."""
    out = str(text or "")
    if not out:
        return out
    for pattern, replacement in OFFICIAL_COMPANY_NAME_RULES:
        out = re.sub(pattern, replacement, out)
    return out


def is_korean_news_source(source_name: str, source_url: str = "") -> bool:
    """Return True if the article publisher or domain belongs to South Korea."""
    host = urlparse(str(source_url or "")).netloc.lower()
    if host.endswith(".kr"):
        return True
    name = str(source_name or "").strip()
    if re.search(r"[가-힣]", name):
        return True
    low = name.lower()
    return any(
        k in low
        for k in (
            "yonhap", "zdnet korea", "etnews", "hankyung", "mk.co.kr", "chosun",
            "joongang", "donga", "kbs", "mbc", "sbs", "bank of korea", "kosis", "mfds",
        )
    )


def strip_publisher_suffix(title: str, source_name: str = "", source_url: str = "") -> str:
    """Remove trailing Google News RSS suffixes and suppress Korean subtitles."""
    cleaned = str(title or "").strip()
    if not cleaned:
        return cleaned
    if is_korean_news_source(source_name, source_url) or re.search(r"[가-힣]", cleaned):
        return ""
    for sep in (" - ", " | ", " — ", " – "):
        if sep in cleaned:
            head, tail = cleaned.rsplit(sep, 1)
            tail_s = tail.strip()
            if not head.strip() or not tail_s:
                continue
            low_tail = tail_s.lower()
            src_low = str(source_name or "").strip().lower()
            is_known = (
                (src_low and (low_tail == src_low or src_low in low_tail or low_tail in src_low))
                or any(
                    k in low_tail
                    for k in (
                        "reuters", "bloomberg", "financial times", "wsj", "wall street journal",
                        "techcrunch", "the verge", "cnbc", "bbc", "cnn", "npr", "pbs", "dw",
                        "france 24", "scmp", "south china morning post", "caixin", "xinhua",
                        "cgtn", "nikkei", "nhk", "wired", "ars technica", "guardian", "verge",
                        "tom's hardware", "ee times", "stat news", "fierce", "nature", "nejm",
                        "연합뉴스", "전자신문", "zdnet", "kbs", ".com", ".co.kr", ".org", ".net",
                    )
                )
            )
            if is_known or (len(tail_s) <= 32 and len(tail_s.split()) <= 4 and sep == " - "):
                cleaned = head.strip()
                break
    return cleaned


def normalize_publisher_name(source_name: str, source_url: str = "") -> str:
    cleaned = str(source_name or "").strip()
    host = urlparse(str(source_url or "")).netloc.lower()
    lowered = cleaned.lower()
    if host.endswith("yna.co.kr") or any(k in cleaned for k in ("韓聯社", "韩联社")) or "yonhap" in lowered:
        return "연합뉴스"
    if host.endswith("reuters.com") or any(k in cleaned for k in ("路透社", "ロイター", "로이터")):
        return "Reuters"
    if host.endswith("bloomberg.com") or any(k in cleaned for k in ("彭博", "ブルームバーグ", "블룸버그")):
        return "Bloomberg"
    if host.endswith("ft.com") or any(k in cleaned for k in ("金融时报", "フィナンシャル・タイムズ")):
        return "Financial Times"
    if host.endswith("wsj.com") or any(k in cleaned for k in ("华尔街日报", "ウォール・ストリート・ジャーナル")):
        return "WSJ"
    if host.endswith("nikkei.com") or any(k in cleaned for k in ("日经", "日本経済新聞")):
        return "Nikkei"
    if host.endswith("nhk.or.jp"):
        return "NHK"
    if host.endswith("zdnet.co.kr"):
        return "ZDNet Korea"
    if host.endswith("etnews.com"):
        return "전자신문"
    return cleaned


def classify_source_tier(url: str, source_name: str, title: str = "", publisher_url: str = "") -> str | None:
    if is_foreign_edition_source(url, source_name, publisher_url=publisher_url):
        return None
    host = urlparse(url).netloc.lower()
    if any(host == dom or host.endswith(f".{dom}") for dom in TIER1_OFFICIAL_DOMAINS):
        return "tier1_official"
    if any(host == dom or host.endswith(f".{dom}") for dom in TIER2_WIRE_DOMAINS):
        return "tier2_wire"
    if any(host == dom or host.endswith(f".{dom}") for dom in TIER3_MEDIA_DOMAINS):
        return "tier3_media"
    if host == "news.google.com" or host.endswith(".news.google.com"):
        if publisher_url:
            pub_host = urlparse(publisher_url).netloc.lower()
            if any(pub_host == dom or pub_host.endswith(f".{dom}") for dom in TIER1_OFFICIAL_DOMAINS):
                return "tier1_official"
            if any(pub_host == dom or pub_host.endswith(f".{dom}") for dom in TIER2_WIRE_DOMAINS):
                return "tier2_wire"
            if any(pub_host == dom or pub_host.endswith(f".{dom}") for dom in TIER3_MEDIA_DOMAINS):
                return "tier3_media"
            return None
        publisher_hint = title.rsplit(" - ", 1)[-1].strip().lower() if " - " in title else ""
        source_lower = source_name.lower()
        effective_pub = publisher_hint or ("" if "google news" in source_lower else source_lower)
        if effective_pub and any(m in effective_pub for m in TIER1_OFFICIAL_MARKERS):
            return "tier1_official"
        hint = f"{effective_pub} {title}".lower()
        if any(m in hint for m in TIER2_WIRE_MARKERS):
            return "tier2_wire"
        if any(m in hint for m in TIER3_MEDIA_MARKERS):
            return "tier3_media"
        return None
    return None


def enforce_formal_korean_style(text: str) -> str:
    cleaned = str(text or "").strip()
    if not cleaned:
        return cleaned

    def _replace_past_ss(match: re.Match[str]) -> str:
        syl, punct = match.group(1), match.group(2)
        code = ord(syl)
        if 0xAC00 <= code <= 0xD7A3 and (code - 0xAC00) % 28 == 20:
            return f"{syl}습니다{punct}"
        return match.group(0)

    cleaned = re.sub(r"([가-힣])다([.?!])", _replace_past_ss, cleaned)
    replacements: tuple[tuple[str, str], ...] = (
        (r"([가-힣])하고 있다([.?!])", r"\1하고 있습니다\2"),
        (r"([가-힣])되고 있다([.?!])", r"\1되고 있습니다\2"),
        (r"([가-힣])고 있다([.?!])", r"\1고 있습니다\2"),
        (r"수 있다([.?!])", r"수 있습니다\1"),
        (r"수 없다([.?!])", r"수 없습니다\1"),
        (r"([가-힣])된다([.?!])", r"\1됩니다\2"),
        (r"([가-힣])한다([.?!])", r"\1합니다\2"),
        (r"([가-힣])인다([.?!])", r"\1입니다\2"),
        (r"([가-힣])보인다([.?!])", r"\1보입니다\2"),
        (r"([가-힣])나타난다([.?!])", r"\1나타납니다\2"),
        (r"([가-힣])커진다([.?!])", r"\1커집니다\2"),
        (r"([가-힣])높아진다([.?!])", r"\1높아집니다\2"),
        (r"([가-힣])낮아진다([.?!])", r"\1낮아집니다\2"),
        (r"([가-힣])있다([.?!])", r"\1있습니다\2"),
        (r"([가-힣])없다([.?!])", r"\1없습니다\2"),
        (r"([가-힣])이다([.?!])", r"\1입니다\2"),
    )
    for pattern, repl in replacements:
        cleaned = re.sub(pattern, repl, cleaned)
    return cleaned


PHYSICAL_AI_KEYWORDS: tuple[str, ...] = (
    "humanoid", "휴머노이드", "optimus", "옵티머스", "boston dynamics", "보스턴다이내믹스",
    "figure ai", "unitree", "유니트리", "agility robotics", "1x ", "apptronik", "sanctuary ai",
    "fourier", "agibot", "ubtech", "neura robotics", "레인보우로보틱스", "에이로봇",
    "robot", "robotics", "로봇", "로보틱스", "robotaxi", "로보택시", "autonomous", "자율주행",
    "waymo", "웨이모", "zoox", "wayve", "baidu apollo", "pony.ai", "weride", "aurora innovation",
    "mobileye", "nuro", "momenta", "waabi", "오토노머스에이투지", "라이드플럭스", "포티투닷",
    "fsd", "self-driving", "world model", "월드모델", "isaac", "cosmos", "gr00t",
    "gemini robotics", "physical ai", "피지컬 ai", "vla", "physical intelligence",
    "world labs", "skild ai", "field ai", "dyna robotics", "cobot", "협동로봇",
    "fanuc", "abb robot", "kuka", "yaskawa", "universal robots", "symbotic", "intrinsic",
    "dexterity", "두산로보틱스", "hd현대로보틱스", "뉴로메카", "트위니", "네이버랩스", "naver labs",
    "drone", "드론", "uam", "evtol", "무인", "skydio", "zipline", "joby", "archer",
    "anduril", "shield ai", "파블로항공", "니어스랩", "아비커스", "embodied ai",
)

EXCLUDED_DOMAIN_KEYWORDS: tuple[str, ...] = (
    "임상시험", "병원 ai", "환자 진단", "의료기기", "디지털치료제", "hospital ai",
    "clinical trial", "신약 개발", "유전체", "목표주가", "price target",
    "affair", "scandal", "찌라시", "열애설", "사생활",
)

BANNED_SLOP_PHRASES: tuple[str, ...] = (
    "혁명적", "게임 체인저", "충격적", "압도적", "기적", "반드시 주목해야", "세상을 바꿀",
    "인간 노동을 완전히 대체했다", "완전 자율주행이 완성됐다",
)


def load_topic_tags() -> list[str]:
    default_tags = [
        "제품출시", "양산", "실증", "파운데이션", "시뮬레이션",
        "제어기술", "안전규제", "투자", "파트너십", "상용화",
    ]
    if not TOPIC_TAGS_PATH.exists():
        return default_tags
    try:
        data = json.loads(TOPIC_TAGS_PATH.read_text(encoding="utf-8"))
        tags = data.get("tags", [])
        return [str(t).strip() for t in tags if str(t).strip()] or default_tags
    except (OSError, json.JSONDecodeError):
        return default_tags


def normalize_single_topic(raw_topic: str, known_tags: list[str]) -> str:
    cleaned = str(raw_topic or "").strip()
    if "/" in cleaned:
        cleaned = cleaned.split("/", 1)[0].strip()
    cleaned = cleaned.replace("·", "")
    if cleaned in known_tags:
        return cleaned
    lowered = cleaned.lower()
    mapping = (
        (("규제", "허가", "안전", "regulation", "safety"), "안전규제"),
        (("양산", "생산", "production", "mass"), "양산"),
        (("시뮬", "simulation", "digital twin"), "시뮬레이션"),
        (("파운데이션", "vla", "모델", "foundation"), "파운데이션"),
        (("제어", "액추에이터", "control"), "제어기술"),
        (("실증", "테스트", "파일럿", "pilot", "trial"), "실증"),
        (("투자", "펀딩", "funding", "investment"), "투자"),
        (("파트너", "계약", "협력", "partnership"), "파트너십"),
        (("상용", "도입", "배포", "deploy", "commercial"), "상용화"),
        (("출시", "공개", "발표", "launch", "unveil"), "제품출시"),
    )
    for keywords, target in mapping:
        if any(k in lowered for k in keywords):
            return target
    if cleaned and len(cleaned) <= 20:
        if cleaned not in known_tags:
            known_tags.append(cleaned)
        return cleaned
    return "제품출시"


class PhysicalNewsItem(BaseModel):
    item_id: str = Field(..., pattern=r"^[A-Z0-9-]{6,64}$")
    story_key: str = Field(..., pattern=r"^[A-Z0-9-]{4,48}$")
    domain: AllowedDomain
    region: Literal["국내", "해외"] = "해외"
    source_type: Literal["공식", "뉴스"] = "공식"
    topic: str = Field(..., min_length=2, max_length=32)
    title: str = Field(..., min_length=8, max_length=140)
    original_title: str = Field(default="", max_length=180)
    published_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    summary: str = Field(..., min_length=160, max_length=560)
    takeaway: str = Field(..., min_length=12, max_length=220)
    source_name: str = Field(..., min_length=2, max_length=60)
    candidate_index: int | None = None
    source_url: str = Field(default="", max_length=1000)
    is_material_followup: bool = False
    followup_type: Literal["양산·출시", "실증·상용화", "안전규제", "해당 없음"] = "해당 없음"
    is_physical_ai_scope: bool = True

    @field_validator("item_id", mode="before")
    @classmethod
    def normalize_item_id(cls, value: Any) -> str:
        return re.sub(r"[^A-Z0-9-]+", "-", str(value).strip().upper()).strip("-")[:64].strip("-")

    @field_validator("story_key", mode="before")
    @classmethod
    def normalize_story_key(cls, value: Any) -> str:
        return re.sub(r"[^A-Z0-9-]+", "-", str(value).strip().upper()).strip("-")[:48].strip("-")

    @field_validator("source_url")
    @classmethod
    def validate_source_url(cls, value: str) -> str:
        cleaned = str(value or "").strip()
        if not cleaned.startswith(("https://", "http://")):
            raise ValueError("source_url must start with https:// or http://")
        if re.search(r"[\s\x00-\x1f\x7f]", cleaned):
            raise ValueError("source_url must not contain whitespace or control characters")
        host = urlparse(cleaned).netloc.lower()
        if not host:
            raise ValueError("source_url must include a valid host")
        return cleaned


class TriageSelectionResponse(BaseModel):
    selected_indices: list[int] = Field(default_factory=list)


class PhysicalNewsBatchResponse(BaseModel):
    items: list[PhysicalNewsItem] = Field(default_factory=list, max_length=40)


class QuotaExhaustedError(RuntimeError):
    pass


def strip_schema_constraints(node: Any) -> Any:
    if isinstance(node, dict):
        excluded = {"pattern", "minLength", "maxLength", "minItems", "maxItems"}
        return {k: strip_schema_constraints(v) for k, v in node.items() if k not in excluded}
    if isinstance(node, list):
        return [strip_schema_constraints(item) for item in node]
    return node


def resolve_triage_model() -> str:
    return os.getenv("GEMINI_TRIAGE_MODEL", DEFAULT_TRIAGE_MODEL).strip() or DEFAULT_TRIAGE_MODEL


def resolve_model_chain() -> list[str]:
    chain_env = os.getenv("GEMINI_MODEL_CHAIN", "").strip()
    if chain_env:
        models = [m.strip() for m in chain_env.split(",") if m.strip()]
        if models:
            return models
    single_env = os.getenv("GEMINI_MODEL", "").strip()
    return [single_env] if single_env else list(DEFAULT_DRAFT_MODEL_CHAIN)


def parse_rss_pubdate(raw_date: str | None) -> datetime | None:
    if not raw_date:
        return None
    cleaned = raw_date.strip()
    try:
        dt = parsedate_to_datetime(cleaned)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        pass
    try:
        dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def is_candidate_text(text: str) -> bool:
    lowered = text.lower()
    if any(banned in lowered for banned in EXCLUDED_DOMAIN_KEYWORDS):
        return False
    return any(keyword in lowered for keyword in PHYSICAL_AI_KEYWORDS)


def _extract_feed_entries(root: ET.Element) -> list[tuple[str, str, str | None, str, str, str]]:
    records: list[tuple[str, str, str | None, str, str, str]] = []
    rss_items = root.findall(".//item")
    if rss_items:
        for item_el in rss_items[:60]:
            title_el = item_el.find("title")
            link_el = item_el.find("link")
            pub_el = item_el.find("pubDate")
            desc_el = item_el.find("description")
            src_el = item_el.find("source")
            records.append((
                title_el.text.strip() if title_el is not None and title_el.text else "",
                link_el.text.strip() if link_el is not None and link_el.text else "",
                pub_el.text if pub_el is not None else None,
                desc_el.text.strip() if desc_el is not None and desc_el.text else "",
                src_el.text.strip() if src_el is not None and src_el.text else "",
                (src_el.get("url") or "").strip() if src_el is not None else "",
            ))
        return records
    for entry_el in root.findall(f".//{ATOM_NS}entry")[:60]:
        title_el = entry_el.find(f"{ATOM_NS}title")
        pub_el = entry_el.find(f"{ATOM_NS}published")
        if pub_el is None:
            pub_el = entry_el.find(f"{ATOM_NS}updated")
        summary_el = entry_el.find(f"{ATOM_NS}summary")
        if summary_el is None:
            summary_el = entry_el.find(f"{ATOM_NS}content")
        link = ""
        for link_el in entry_el.findall(f"{ATOM_NS}link"):
            rel = (link_el.get("rel") or "alternate").lower()
            href = (link_el.get("href") or "").strip()
            if href and rel == "alternate":
                link = href
                break
            if href and not link:
                link = href
        records.append((
            title_el.text.strip() if title_el is not None and title_el.text else "",
            link,
            pub_el.text if pub_el is not None else None,
            summary_el.text.strip() if summary_el is not None and summary_el.text else "",
            "",
            "",
        ))
    return records


def _month_bounds(target_month: str) -> tuple[str, str]:
    year, month = map(int, target_month.split("-"))
    start = f"{year:04d}-{month:02d}-01"
    if month == 12:
        end = f"{year + 1:04d}-01-01"
    else:
        end = f"{year:04d}-{month + 1:02d}-01"
    return start, end


def _date_range_5day_windows(start_date: str, end_date: str) -> list[tuple[str, str]]:
    """Split inclusive YYYY-MM-DD range into 5-day [cur, nxt) windows for Google News RSS."""
    start_d = date.fromisoformat(start_date)
    end_excl = date.fromisoformat(end_date) + timedelta(days=1)
    windows: list[tuple[str, str]] = []
    cur = start_d
    while cur < end_excl:
        nxt = min(cur + timedelta(days=5), end_excl)
        windows.append((cur.isoformat(), nxt.isoformat()))
        cur = nxt
    return windows


def _month_5day_windows(target_month: str) -> list[tuple[str, str]]:
    """Split YYYY-MM into 6 five-day windows to avoid Google News RSS 100-item cap."""
    start_s, next_month_s = _month_bounds(target_month)
    end_s = (date.fromisoformat(next_month_s) - timedelta(days=1)).isoformat()
    return _date_range_5day_windows(start_s, end_s)


def _validate_and_normalize_range(
    start_date: str,
    end_date: str,
    target_month: str,
    today_utc: date,
) -> tuple[str, str]:
    """Validate and normalize inclusive backfill date range."""
    s_raw = start_date.strip()
    e_raw = end_date.strip()
    if s_raw or e_raw:
        if not s_raw or not e_raw:
            raise ValueError("Both --start-date and --end-date must be provided together.")
        start_d = date.fromisoformat(s_raw)
        end_d = date.fromisoformat(e_raw)
        if start_d > end_d:
            raise ValueError(f"start_date ({s_raw}) must be <= end_date ({e_raw}).")
        if end_d > today_utc:
            print(f"[Range] Clamping end_date {end_d.isoformat()} -> {today_utc.isoformat()}", flush=True)
            end_d = today_utc
        span_days = (end_d - start_d).days + 1
        if span_days > 60:
            print(
                f"[Range Warning] {span_days} days requested (>60d); run may stop at budget_sec and resume on re-run.",
                flush=True,
            )
        return start_d.isoformat(), end_d.isoformat()
    if target_month:
        s_str, next_m_str = _month_bounds(target_month)
        end_d = min(date.fromisoformat(next_m_str) - timedelta(days=1), today_utc)
        return s_str, end_d.isoformat()
    return "", ""


def _gn_url(query: str, loc: str = "hl=en-US&gl=US&ceid=US:en") -> str:
    return f"https://news.google.com/rss/search?q={urllib.parse.quote(query)}&{loc}"


def collect_candidates(
    lookback_days: int,
    reported_map: dict[str, Any],
    seen_urls: dict[str, Any],
    target_month: str = "",
    start_date: str = "",
    end_date: str = "",
    ignore_seen_cache: bool = False,
) -> list[dict[str, str]]:
    is_range_mode = bool((start_date and end_date) or target_month)
    kr_sites = "(site:www.yna.co.kr OR site:zdnet.co.kr OR site:etnews.com OR site:hankyung.com OR site:mk.co.kr OR site:irobotnews.com)"
    en_query_specs: tuple[tuple[str, str, int], ...] = (
        ("Google News Humanoid Global A", "(\"humanoid robot\" OR \"Boston Dynamics\" OR \"Figure AI\" OR \"Tesla Optimus\" OR Unitree OR \"Agility Robotics\")", 3),
        ("Google News Humanoid Global B", "(Apptronik OR \"Sanctuary AI\" OR Agibot OR UBTECH OR \"Fourier robot\" OR \"Neura Robotics\")", 7),
        ("Google News Autonomous A", "(Waymo OR Zoox OR robotaxi OR Wayve OR \"Pony.ai\" OR WeRide)", 3),
        ("Google News Autonomous B", "(\"Baidu Apollo\" OR \"Aurora Innovation\" OR Mobileye OR Nuro OR Waabi OR \"self-driving\")", 7),
        ("Google News Industrial Robotics A", "(\"industrial robot\" OR cobot OR FANUC OR \"ABB Robotics\" OR KUKA OR Yaskawa)", 7),
        ("Google News Industrial Robotics B", "(\"Universal Robots\" OR Symbotic OR \"Amazon Robotics\" OR \"Intrinsic robot\" OR \"Dexterity robot\")", 7),
        ("Google News World Model & VLA", "(\"world model\" OR \"Physical AI\" OR \"NVIDIA Isaac\" OR \"NVIDIA Cosmos\" OR GR00T OR \"Gemini Robotics\")", 7),
        ("Google News Embodied AI Labs", "(\"Physical Intelligence\" OR \"World Labs\" OR \"Skild AI\" OR \"Field AI\" OR \"Dyna Robotics\")", 7),
        ("Google News Drones & eVTOL", "(\"autonomous drone\" OR Skydio OR Zipline OR \"Joby Aviation\" OR \"Archer Aviation\" OR Anduril)", 7),
    )
    kr_query_specs: tuple[tuple[str, str], ...] = (
        ("Google News KR Physical A", f"(휴머노이드 OR 로보택시 OR 자율주행 OR \"피지컬 AI\" OR 레인보우로보틱스 OR 두산로보틱스) {kr_sites}"),
        ("Google News KR Physical B", f"(HD현대로보틱스 OR 네이버랩스 OR 오토노머스에이투지 OR 포티투닷 OR 니어스랩 OR 아비커스) {kr_sites}"),
    )
    if is_range_mode:
        windows = (
            _date_range_5day_windows(start_date, end_date)
            if (start_date and end_date)
            else _month_5day_windows(target_month)
        )
        feeds = []
        for w_start, w_end in windows:
            tag = f"{w_start[5:]}~{w_end[5:]}"
            for label, query, _days in en_query_specs:
                feeds.append((f"{label} Backfill ({tag})", _gn_url(f"{query} after:{w_start} before:{w_end}")))
            for label, query in kr_query_specs:
                feeds.append((f"{label} Backfill ({tag})", _gn_url(f"{query} after:{w_start} before:{w_end}", "hl=ko&gl=KR&ceid=KR:ko")))
    else:
        feeds = []
        for label, query, min_days in en_query_specs:
            feeds.append((label, _gn_url(f"{query} when:{max(lookback_days, min_days)}d")))
        kr_days = max(lookback_days, 3)
        for label, query in kr_query_specs:
            feeds.append((label, _gn_url(f"{query} when:{kr_days}d", "hl=ko&gl=KR&ceid=KR:ko")))
        feeds.extend([
            ("IEEE Spectrum Robotics", "https://spectrum.ieee.org/feeds/topic/robotics.rss"),
            ("DroneDJ", "https://dronedj.com/feed/"),
            ("Nvidia Newsroom", "https://nvidianews.nvidia.com/releases.xml"),
            ("TechCrunch", "https://techcrunch.com/category/artificial-intelligence/feed/"),
            ("The Verge", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
            ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/technology-lab"),
            ("CNBC Tech", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=19854910"),
            ("BBC Technology", "https://feeds.bbci.co.uk/news/technology/rss.xml"),
            ("NHK 과학·IT", "https://www3.nhk.or.jp/rss/news/cat3.xml"),
        ])
    reported_source_urls = {
        str(entry.get("source_url", "")).strip()
        for entry in reported_map.values()
        if isinstance(entry, dict)
    }
    cutoff_dt = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    candidates: list[dict[str, str]] = []
    batch_urls: set[str] = set()

    for source_label, feed_url in feeds:
        added = 0
        try:
            if "news.google.com" in feed_url:
                time.sleep(1.2 if is_range_mode else 0.8)
            resp = _fetch_rss_with_retry(feed_url, timeout=10)
            if not resp.ok:
                print(f"[Feed] {source_label}: HTTP {resp.status_code}", flush=True)
                continue
            root = ET.fromstring(resp.text)
            for title, link, raw_date, desc, src_pub, src_url in _extract_feed_entries(root):
                if not title or not link or link in batch_urls or link in reported_source_urls:
                    continue
                if not ignore_seen_cache and link in seen_urls:
                    continue
                pub_dt = parse_rss_pubdate(raw_date)
                if start_date and end_date:
                    if pub_dt is not None:
                        pub_iso_check = pub_dt.strftime("%Y-%m-%d")
                        if pub_iso_check < start_date or pub_iso_check > end_date:
                            continue
                elif target_month:
                    if pub_dt is not None and not pub_dt.strftime("%Y-%m-%d").startswith(target_month):
                        continue
                elif pub_dt is not None and pub_dt < cutoff_dt:
                    continue
                clean_desc = re.sub(r"<[^>]+>", " ", desc)[:320].strip()
                if not is_candidate_text(f"{title} {clean_desc}"):
                    continue
                raw_source = src_pub if src_pub else source_label
                source_tier = classify_source_tier(link, raw_source, title, publisher_url=src_url)
                if source_tier is None:
                    continue
                batch_urls.add(link)
                candidates.append({
                    "source_name": normalize_publisher_name(raw_source, src_url if src_url else link),
                    "source_tier": source_tier,
                    "title": title,
                    "url": link,
                    "published_date": pub_dt.strftime("%Y-%m-%d") if pub_dt is not None else datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                    "snippet": clean_desc,
                })
                added += 1
            print(f"[Feed] {source_label}: {added} unseen candidate(s)", flush=True)
        except (requests.RequestException, ET.ParseError) as exc:
            print(f"[Feed] {source_label}: skipped ({exc})", flush=True)

    candidates.sort(key=lambda item: item.get("published_date", ""), reverse=True)
    print(f"[Candidates] total={len(candidates)}", flush=True)
    return candidates


def build_triage_prompt(active_story_keys: list[str], candidates: list[dict[str, str]]) -> str:
    compact_candidates = [
        {
            "idx": idx,
            "date": item.get("published_date", ""),
            "source": item.get("source_name", ""),
            "source_tier": item.get("source_tier", "tier3_media"),
            "title": item.get("title", ""),
            "snippet": str(item.get("snippet", ""))[:200],
        }
        for idx, item in enumerate(candidates)
    ]
    return (
        '아래 RSS/Atom 신규 후보 목록에서 피지컬 AI 카드 브리핑으로 작성할 가치가 있는 후보의 idx만 선별하여 '
        '{"selected_indices": [...]} 형식으로 반환하십시오.\n\n'
        "[1. 포함 기준 (Include)]\n"
        "- 대상 도메인 (5개): 휴머노이드, 자율주행, 산업로보틱스, 월드모델, 무인이동체\n"
        "- 주제: 이족보행·휴머노이드 로봇 공개·양산·현장 투입(Tesla Optimus, Figure, Boston Dynamics, Unitree, Agility, 1X 등), "
        "자율주행 로보택시·FSD·상용 운행 인허가(Waymo, Zoox, Tesla, Baidu Apollo, Wayve 등), 물류·제조용 산업로보틱스 및 협동로봇(FANUC, ABB, KUKA, 현대차그룹 등), "
        "로봇 파운데이션 모델·VLA·월드모델·물리 시뮬레이션(Nvidia Isaac/Cosmos, Physical Intelligence, World Labs 등), "
        "자율 드론·UAM·무인 선박/지상차량 등 무인이동체, 로보틱스 안전 규제·대규모 투자·상용화 파트너십\n"
        "- 단독 공식 발표나 단일 매체 기사라도 위 기준에 부합하는 실질적 뉴스라면 반드시 선택하십시오. 화제성(중복 보도 수)은 선택 기준이 아닙니다.\n"
        "- [공식 출시 및 안전·리콜 사고 보호] source_tier가 'tier1_official'인 공식 발표(신규 로봇·모델·상용화·인허가)는 기존 유사 기사와 대상 모델·서비스가 다르면 별도 신규 사건으로 반드시 선택하십시오. "
        "또한 자율주행·로봇·드론 관련 안전 사고, 리콜, 규제 조사, 사이버 보안 침해 기사도 반드시 포함하십시오.\n\n"
        "[2. 제외 기준 (Exclude)]\n"
        "- 순수 텍스트·챗봇·코딩·검색 등 소프트웨어 전용 프론티어 AI 모델 기사 (프론티어 AI 섹터 관할)\n"
        "- GPU·파운드리·메모리·노광장비 등 반도체 칩 제조·공급망 전용 기사 (반도체 섹터 관할)\n"
        "- 병원·임상·의료영상·디지털치료제·신약 등 헬스케어·바이오 AI 기사 (헬스케어 AI 섹터 관할)\n"
        "- 단순 주가 등락 중계, 증권사 목표주가 리포트, 일반 내연기관·전기차 판매량·신차 출시(자율주행과 무관한 경우), 미확인 루머·찌라시·의견 칼럼\n"
        "- 아래 [최근 14일 기보도 스토리 키]의 단순 재보도 (단, '양산·출시', '실증·상용화', '안전규제'에 해당하는 실질적 후속 사실이 추가된 경우는 포함)\n\n"
        "[3. 동일 사건 중복 제거 및 출처 신뢰도 우선순위]\n"
        "- 여러 후보가 동일한 사건·발표를 다루는 경우, 반드시 가장 권위 있는 출처 딱 1건만 선택하십시오.\n"
        "- 출처 신뢰도 우선순위: tier1_official(로보틱스·자율주행 기업 공식 뉴스룸·정부 규제 기관) > tier2_wire(Reuters·Bloomberg·WSJ·FT·연합뉴스·NHK·Nikkei 등 1차 통신사/경제지) > tier3_media(BBC·CNN·CNBC·SCMP·전자신문·ZDNet·TechCrunch·The Verge·Ars Technica·Wired·IEEE Spectrum 등 공영방송·IT/공학 전문지)\n"
        "- tier3_media 미만의 출처(비공식 블로그·커뮤니티·미검증 매체 등)는 반드시 제외하십시오.\n"
        "- 같은 등급 내에서는 공식 발표 수치·사실이 가장 구체적인 1건을 선택하십시오.\n\n"
        "[4. 출력 규칙]\n"
        '- 기준에 맞는 신규 뉴스가 없으면 {"selected_indices": []}를 반환하십시오.\n'
        "- 입력 목록에 존재하는 idx 정수만 중복 없이 오름차순으로 반환하십시오.\n\n"
        f"[최근 14일 기보도 스토리 키]\n{json.dumps(active_story_keys, ensure_ascii=False)}\n\n"
        f"[신규 후보 목록]\n{json.dumps(compact_candidates, ensure_ascii=False, indent=2)}\n"
    )


def _is_google_news_host(url: str) -> bool:
    host = urlparse(str(url or "").strip()).netloc.lower()
    return host == "news.google.com" or host.endswith(".news.google.com")


def _is_bad_redirect_host(url: str) -> bool:
    host = urlparse(str(url or "").strip()).netloc.lower()
    return any(
        host == bh or host.endswith(f".{bh}")
        for bh in ("news.google.com", "consent.google.com", "accounts.google.com")
    )


def resolve_google_news_url(url: str) -> tuple[str, str]:
    """Decode a Google News RSS URL into the canonical publisher URL.

    Returns (resolved_url, status) where status is 'ok', 'broken', or 'fallback'.
    """
    cleaned = str(url or "").strip()
    if not _is_google_news_host(cleaned):
        return cleaned, "ok"
    if re.search(r"[\s\x00-\x1f\x7f]", cleaned):
        return "", "broken"
    browser_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
    }
    try:
        resp = requests.get(cleaned, headers=browser_headers, timeout=10, allow_redirects=True)
        if resp.status_code in (400, 404, 410):
            return "", "broken"
        if resp.status_code == 429 or resp.status_code >= 500 or not resp.ok:
            return cleaned, "fallback"
        final_host = urlparse(resp.url).netloc.lower()
        if any(
            final_host == bh or final_host.endswith(f".{bh}")
            for bh in ("consent.google.com", "accounts.google.com")
        ):
            return cleaned, "fallback"
        html_text = resp.text
        m_sig = re.search(r'data-n-a-sg="([^"]+)"', html_text)
        m_ts = re.search(r'data-n-a-ts="([^"]+)"', html_text)
        m_id = re.search(r'data-n-a-id="([^"]+)"', html_text)
        if not (m_sig and m_ts and m_id):
            return cleaned, "fallback"
        payload = [
            [
                [
                    "Fbv4je",
                    json.dumps(
                        [
                            "garturlreq",
                            [
                                ["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None, 0, 1],
                                "X",
                                "X",
                                1,
                                [1, 1, 1],
                                1,
                                1,
                                None,
                                0,
                                0,
                                None,
                                0,
                            ],
                            m_id.group(1),
                            int(m_ts.group(1)),
                            m_sig.group(1),
                        ]
                    ),
                    None,
                    "generic",
                ]
            ]
        ]
        batch_resp = requests.post(
            "https://news.google.com/_/DotsSplashUi/data/batchexecute",
            data={"f.req": json.dumps(payload)},
            headers={
                "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                "User-Agent": browser_headers["User-Agent"],
            },
            timeout=10,
        )
        if batch_resp.status_code == 429 or batch_resp.status_code >= 500 or not batch_resp.ok:
            return cleaned, "fallback"
        for line in batch_resp.text.splitlines():
            s = line.strip()
            if s.startswith("[") and "garturlres" in s:
                outer = json.loads(s)
                inner = json.loads(outer[0][2])
                if isinstance(inner, list) and len(inner) >= 2 and isinstance(inner[1], str):
                    candidate = inner[1].strip()
                    if (
                        candidate.startswith(("https://", "http://"))
                        and not re.search(r"[\s\x00-\x1f\x7f]", candidate)
                        and not _is_bad_redirect_host(candidate)
                    ):
                        return candidate, "ok"
        if '["wrb.fr","Fbv4je",null,null,null,[5]' in batch_resp.text:
            return "", "broken"
        return cleaned, "fallback"
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
        return cleaned, "fallback"


def bind_grounded_source_url(raw_item: Any, chunk: list[dict[str, str]]) -> bool:
    """Deterministically bind source_url from the input candidate chunk before Pydantic validation."""
    if not isinstance(raw_item, dict):
        return False
    chunk_urls = {str(c.get("url", "")).strip() for c in chunk if str(c.get("url", "")).strip()}
    chunk_rss_to_url = {
        str(c.get("rss_url", "")).strip(): str(c.get("url", "")).strip()
        for c in chunk
        if str(c.get("rss_url", "")).strip() and str(c.get("url", "")).strip()
    }
    cand_idx = raw_item.get("candidate_index")
    if isinstance(cand_idx, int) and not isinstance(cand_idx, bool) and 0 <= cand_idx < len(chunk):
        bound_url = str(chunk[cand_idx].get("url", "")).strip()
        if bound_url:
            raw_item["source_url"] = bound_url
            return True
    raw_url = str(raw_item.get("source_url", "")).strip()
    if raw_url in chunk_urls:
        return True
    if raw_url in chunk_rss_to_url:
        raw_item["source_url"] = chunk_rss_to_url[raw_url]
        return True
    print(f"[SKIP ungrounded source_url] {raw_url}", flush=True)
    return False


def enrich_selected_candidates_with_body(candidates: list[dict[str, str]], max_chars: int = 2500) -> list[dict[str, str]]:
    enriched_list: list[dict[str, str]] = []
    browser_headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"}
    for cand in candidates:
        enriched = dict(cand)
        rss_url = str(cand.get("rss_url") or cand.get("url") or "").strip()
        if not rss_url:
            continue
        enriched["rss_url"] = rss_url
        resolved_url, status = resolve_google_news_url(str(cand.get("url", "")).strip())
        if status == "broken":
            print(f"[SKIP broken Google News URL] {rss_url}", flush=True)
            continue
        if resolved_url != rss_url and _is_google_news_host(rss_url):
            print(f"[ResolveGNews] {rss_url[:60]} -> {resolved_url[:80]}", flush=True)
        enriched["url"] = resolved_url
        url = resolved_url
        host = urlparse(url).netloc.lower()
        if not url or _is_google_news_host(url):
            enriched_list.append(enriched)
            continue
        try:
            resp = requests.get(url, headers=browser_headers, timeout=6)
            if not resp.ok or "text/html" not in resp.headers.get("Content-Type", "").lower():
                enriched_list.append(enriched)
                continue
            m = re.search(r"(?is)<article\b.*?</article>", resp.text)
            raw_html = m.group(0) if m else resp.text
            cleaned = re.sub(r"(?is)<(script|style|noscript|header|footer|nav|aside|svg)\b.*?</\1>", " ", raw_html)
            text = re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", cleaned))).strip()
            if len(text) >= 300 and len(text) > len(str(cand.get("snippet", ""))):
                enriched["snippet"] = text[:max_chars]
        except requests.RequestException:
            pass
        enriched_list.append(enriched)
    return enriched_list


def build_prompt(
    lookback_days: int,
    active_story_keys: list[str],
    candidates: list[dict[str, str]],
    target_month: str = "",
    start_date: str = "",
    end_date: str = "",
) -> str:
    today_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if start_date and end_date:
        period_line = (
            f"오늘 날짜(UTC): {today_utc}. 일회성 기간 백필 대상 기간: {start_date} ~ {end_date} "
            "(일회성 기간 백필 모드이므로 오늘 날짜가 아닌 해당 기간의 후보를 모두 정상 평가하십시오.).\n\n"
        )
    elif target_month:
        start_str, next_month_str = _month_bounds(target_month)
        end_dt = datetime.strptime(next_month_str, "%Y-%m-%d") - timedelta(days=1)
        end_str = end_dt.strftime("%Y-%m-%d")
        period_line = (
            f"오늘 날짜(UTC): {today_utc}. 과거 월 백필 대상 기간: {start_str} ~ {end_str} "
            "(역사적 백필 모드이므로 오늘 날짜가 아닌 해당 월 기간의 후보를 모두 정상 평가하십시오.).\n\n"
        )
    else:
        cutoff_date = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
        period_line = f"오늘 날짜(UTC): {today_utc}. 탐색 대상 기간: {cutoff_date} ~ {today_utc}.\n\n"
    active_keys_text = ", ".join(active_story_keys) if active_story_keys else "없음"
    return (
        period_line
        + "포함 범위 (오직 아래 피지컬 AI 도메인 5개에 해당하는 뉴스만 수집):\n"
        "- domain 필드 허용값 (5개 중 정확히 1개 선택): 휴머노이드, 자율주행, 산업로보틱스, 월드모델, 무인이동체\n"
        "- 대상 주제: 휴머노이드 시제품·양산·공장 투입, 자율주행 로보택시·운행 허가·상용화, 제조·물류 산업로보틱스, 로봇 파운데이션 모델(VLA)·월드모델·물리 시뮬레이션, 자율 드론·UAM·무인이동체, 로보틱스 안전 규제 및 투자·파트너십\n\n"
        "엄격한 제외 범위 (하나라도 해당하면 절대 포함하지 말 것):\n"
        "- 순수 소프트웨어·LLM·챗봇 기사 (프론티어 AI 섹터 관할)\n"
        "- 순수 반도체 칩·파운드리·메모리·장비 기사 (반도체 섹터 관할)\n"
        "- 의료·임상·신약·바이오 AI 기사 (헬스케어 AI 섹터 관할)\n"
        "- 자율주행 기술과 무관한 일반 전기차·완성차 판매량 기사, 단순 주가 중계, 미확인 루머 및 의견 칼럼\n\n"
        "문체·어조 강제 통일 규칙 (어느 모델로 실행되든 반드시 준수):\n"
        "- 기업명은 반드시 공식 사명 표기(NVIDIA, Arm, FANUC, ABB, KUKA, UBTECH, DJI, Pony.ai, WeRide, 1X Technologies, Unitree Robotics, 현대자동차그룹, 레인보우로보틱스, 네이버랩스 등)를 따르십시오. 빅테크·프론티어 AI 랩은 로보틱스·월드모델·자율주행 발표만 포함하십시오.\n"
        "- summary와 takeaway의 모든 문장은 예외 없이 정중한 격식체('~습니다.', '~입니다.')로만 종결하십시오.\n"
        "- 평서체('~다.', '~했다.', '~된다.', '~있다.'), 개조식('~함', '~임'), 해요체('~요.'), 감정적 과장 수식어는 절대 사용하지 마십시오.\n"
        "- 단정적·과장된 평가 금지: 시연 영상이나 단일 기업의 양산 목표에 대해 '인간 노동을 완전히 대체했다', '완전 자율주행이 완성됐다' 같은 단정 표현을 쓰지 마십시오. '~라고 밝혔습니다', '~를 시연했습니다', '상용 양산 검증이 남아 있습니다'처럼 출처 귀속과 확인 상태를 객관적으로 서술하십시오.\n"
        "- 사실·수치·제원·규제·상용화 영향 중심의 건조하고 객관적인 리서치 에디터 어조를 일관되게 유지하십시오.\n\n"
        "출처 및 카드 압축 작성 원칙 (Google Search 그라운딩 미사용):\n"
        "1. 아래 1차 선별을 통과한 후보 목록의 사실만 바탕으로 작성하고, 반드시 해당 후보의 정수 `candidate_index`를 그대로 반환하십시오. 후보에 없는 수치나 URL을 지어내지 마십시오.\n"
        "2. 공신력 검증, source_type 및 원문 제목 병기: tier1_official(기업 공식 뉴스룸·정부 기관)은 source_type='공식', tier2_wire/tier3_media(신뢰 통신사·국영/공영 방송·전문 매체)는 source_type='뉴스'로 표기하십시오. tier3_media 미만 출처는 절대 포함하지 마십시오. 특히 tier2_wire 및 tier3_media의 외국어 기사는 반드시 original_title에 원문 제목을 그대로 병기하되, ' - Reuters', ' - Bloomberg.com' 같은 언론사 접미사는 절대 포함하지 마십시오(한국어 원문 기사 또는 공식 발표는 original_title=\"\").\n"
        "3. 태그 및 지역 규칙: topic에는 '/'나 중간점 없이 반드시 단일 태그('제품출시', '양산', '실증', '파운데이션', '시뮬레이션', '제어기술', '안전규제', '투자', '파트너십', '상용화' 중 1개)만 작성하십시오. region에는 언론사 국적이 아니라 뉴스 주체(기업·기관·현장) 기준으로 한국이 주체면 '국내', 해외가 주체면 '해외'를 지정하십시오. title은 '~입니다/~습니다' 종결을 피하고 간결한 명사형 헤드라인으로 작성하십시오.\n"
        "4. 요약 길이(최소 3줄~최대 5줄) 및 핵심 키워드 보존: summary는 PC 기준 최소 3줄~최대 5줄(180~520자, 최소 3문장, 모든 문장 '~습니다/~입니다' 체)로 작성하십시오. 기사에 등장하는 핵심 고유명사(기업명·로봇/모델명·자율주행 지역·규제 기관명)와 핵심 수치(생산 대수·투자액·운행 건수·일정)를 절대 빠뜨리지 말고 구체적으로 반영하십시오. takeaway에는 과장 없이 1줄 산업·상용화 시사점('~습니다/~입니다' 체)을 작성하십시오.\n"
        f"5. 최근 14일 내 이미 다룬 story_key 목록: [{active_keys_text}]. 단순 재보도는 제외하고, 양산·출시, 실증·상용화, 안전규제 등 실질적 신규 사실이 있을 때만 is_material_followup=true, followup_type=('양산·출시'|'실증·상용화'|'안전규제')로 작성하십시오.\n"
        "6. 기준에 부합하는 신규 소식이 없으면 items를 빈 배열 []로 반환하십시오.\n\n"
        f"1차 선별 통과 후보 목록:\n{json.dumps([dict(cand, candidate_index=idx) for idx, cand in enumerate(candidates)], ensure_ascii=False, indent=2)}\n"
    )


def extract_json_text(interaction: Any) -> str:
    direct = getattr(interaction, "output_text", None)
    if isinstance(direct, str) and direct.strip():
        raw = direct.strip()
    else:
        chunks = [getattr(o, "text", "").strip() for o in getattr(interaction, "outputs", []) or [] if isinstance(getattr(o, "text", None), str) and getattr(o, "text", "").strip()]
        raw = "\n".join(chunks).strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL).strip()
    return raw


def is_retryable_api_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(m in msg for m in ("429", "503", "resource_exhausted", "rate limit", "quota", "service_unavailable", "high demand", "unavailable", "overloaded", "timeout", "timed out"))


def is_rate_limit_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(m in msg for m in ("429", "resource_exhausted", "rate limit", "quota"))


def is_daily_quota_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(m in msg for m in ("perday", "per day", "per_day", "requestsperday", "daily", "rpd"))


def is_model_unavailable_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(m in msg for m in ("404", "not found", "not_found", "unsupported model", "invalid model", "does not exist", "is not supported"))


def is_bad_request_error(exc: Exception) -> bool:
    """Detect HTTP 400 / invalid_request client errors so fallback chain and batch-skip can recover."""
    text = f"{type(exc).__name__} {exc}".lower()
    return any(
        m in text
        for m in ("400", "invalid_request", "invalid argument", "badrequesterror", "createinteractionclienterror")
    )


@contextmanager
def _wall_clock_timeout(seconds: int) -> Iterator[None]:
    if not hasattr(signal, "SIGALRM"):
        yield
        return

    def _raise(_s: int, _f: Any) -> None:
        raise TimeoutError(f"Gemini call exceeded {seconds}s wall-clock timeout")

    prev = signal.signal(signal.SIGALRM, _raise)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, prev)


def _create_genai_client(api_key: str) -> Any:
    from google import genai
    try:
        return genai.Client(api_key=api_key, http_options={"retry_options": {"attempts": 1}})
    except Exception:
        return genai.Client(api_key=api_key)


def _pace_model_call(model_name: str, min_interval: float = MIN_CALL_INTERVAL_SECONDS) -> None:
    last_ts = _LAST_MODEL_CALL_AT.get(model_name)
    if last_ts is not None:
        elapsed = time.monotonic() - last_ts
        if elapsed < min_interval:
            time.sleep(min_interval - elapsed)
    _LAST_MODEL_CALL_AT[model_name] = time.monotonic()


def call_gemini_with_retry_and_fallback(
    client: Any,
    system_instruction: str,
    prompt: str,
    schema: dict[str, Any],
    models: list[str] | None = None,
    max_output_tokens: int = 8192,
    gemma_min_interval: float | None = None,
) -> tuple[str, str]:
    model_chain = models if models is not None else resolve_model_chain()
    http_timeout = float(os.getenv("GEMINI_HTTP_TIMEOUT", "45") or "45")
    wall_timeout = int(os.getenv("GEMINI_WALL_TIMEOUT", "75") or "75")
    last_error: Exception | None = None
    saw_quota_error = False
    for model_name in model_chain:
        rpm_retried = False
        pace_interval = (
            gemma_min_interval
            if (gemma_min_interval is not None and model_name.startswith("gemma"))
            else MIN_CALL_INTERVAL_SECONDS
        )
        for attempt in range(1, 4):
            _pace_model_call(model_name, min_interval=pace_interval)
            print(f"[Gemini] Requesting {model_name} (attempt {attempt}/3)...", flush=True)
            try:
                with _wall_clock_timeout(wall_timeout):
                    gen_config: dict[str, Any] = {"max_output_tokens": max_output_tokens}
                    if not model_name.startswith("gemma"):
                        gen_config["thinking_level"] = "low"
                    interaction = client.interactions.create(
                        model=model_name,
                        system_instruction=system_instruction,
                        input=prompt,
                        generation_config=gen_config,
                        response_format={"type": "text", "mime_type": "application/json", "schema": schema},
                        store=False,
                        timeout=http_timeout,
                    )
                return extract_json_text(interaction), model_name
            except Exception as exc:
                last_error = exc
                err_snippet = str(exc).replace("\n", " ")[:200]
                if is_model_unavailable_error(exc):
                    print(f"[Fallback] {model_name} unavailable ({err_snippet})", flush=True)
                    break
                if is_rate_limit_error(exc):
                    saw_quota_error = True
                    if is_daily_quota_error(exc):
                        break
                    if not rpm_retried and attempt < 3:
                        rpm_retried = True
                        time.sleep(18.0 + random.uniform(0.0, 2.0))
                        continue
                    break
                if is_retryable_api_error(exc) and attempt < 3:
                    time.sleep(10.0 * attempt + random.uniform(0.0, 2.0))
                    continue
                if is_retryable_api_error(exc):
                    break
                if is_bad_request_error(exc):
                    print(f"[Fallback] {model_name} rejected request with 400 ({err_snippet}); switching model.", flush=True)
                    break
                raise
    if saw_quota_error:
        raise QuotaExhaustedError(f"All models exhausted quota: {last_error}")
    if last_error is not None:
        raise last_error
    return "", ""


def parse_iso_date(date_text: str) -> datetime | None:
    if not date_text:
        return None
    try:
        cleaned = date_text.strip()
        if len(cleaned) == 10:
            return datetime.strptime(cleaned, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def prune_expired_reports(reported_map: dict[str, Any], now_utc: datetime, ttl_days: int = RETENTION_DAYS) -> dict[str, Any]:
    cutoff = now_utc - timedelta(days=ttl_days)
    kept: dict[str, Any] = {}
    for key, entry in reported_map.items():
        dt = parse_iso_date(str(entry.get("recorded_at") or entry.get("published_date") or "")) if isinstance(entry, dict) else parse_iso_date(str(entry))
        if dt is None or dt >= cutoff:
            kept[key] = entry
    return kept


def verify_live_source_url(url: str) -> bool:
    cleaned = str(url or "").strip()
    if not cleaned.startswith(("https://", "http://")) or re.search(r"[\s\x00-\x1f\x7f]", cleaned):
        return False
    browser_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
    }
    try:
        resp = requests.get(cleaned, headers=browser_headers, timeout=6, allow_redirects=True, stream=True)
        if resp.status_code in (400, 404, 410):
            return False
        final_path = urlparse(resp.url).path.rstrip("/").lower()
        return final_path not in ("", "/changelog", "/news", "/blog", "/articles", "/press")
    except requests.RequestException:
        return True


def is_clean_item(item: PhysicalNewsItem) -> bool:
    if not item.is_physical_ai_scope:
        return False
    combined = " ".join([item.title, item.topic, item.summary, item.takeaway])
    lowered = combined.lower()
    if any(b in lowered for b in EXCLUDED_DOMAIN_KEYWORDS):
        return False
    if any(s in combined for s in BANNED_SLOP_PHRASES):
        return False
    return verify_live_source_url(item.source_url)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate SentryRadar Physical AI news.")
    parser.add_argument("--lookback-days", type=int, default=2)
    parser.add_argument("--month", default="")
    parser.add_argument("--start-date", default="")
    parser.add_argument("--end-date", default="")
    parser.add_argument("--ignore-seen-cache", action="store_true")
    parser.add_argument("--backfill-mode", action="store_true")
    args = parser.parse_args(argv)
    target_month = args.month.strip()
    now_utc = datetime.now(timezone.utc)
    now_iso = now_utc.isoformat()
    start_date, end_date = _validate_and_normalize_range(
        args.start_date, args.end_date, target_month, now_utc.date()
    )
    is_backfill = bool(args.backfill_mode or target_month or (start_date and end_date))
    ignore_seen_cache = bool(args.ignore_seen_cache)
    reported_payload = json.loads(REPORTED_PATH.read_text(encoding="utf-8")) if REPORTED_PATH.exists() else {"reported": {}, "seen_urls": {}}
    reported_map = prune_expired_reports(reported_payload.get("reported", {}), now_utc)
    seen_urls = prune_expired_reports(reported_payload.get("seen_urls", {}), now_utc)
    pruned_changed = (len(reported_map) != len(reported_payload.get("reported", {}))) or (len(seen_urls) != len(reported_payload.get("seen_urls", {})))
    reported_payload["reported"] = reported_map
    reported_payload["seen_urls"] = seen_urls
    active_story_keys = sorted({str(e.get("story_key", "")) for e in reported_map.values() if isinstance(e, dict) and e.get("story_key")})

    rss_candidates = collect_candidates(
        args.lookback_days,
        reported_map,
        seen_urls,
        target_month=target_month,
        start_date=start_date,
        end_date=end_date,
        ignore_seen_cache=ignore_seen_cache,
    )
    candidate_source_by_url = {
        str(cand.get("url", "")).strip(): str(cand.get("source_name", "")).strip()
        for cand in rss_candidates
        if cand.get("url") and cand.get("source_name")
    }
    if not rss_candidates:
        print("No new Physical AI candidates detected; skipping Gemini call.", flush=True)
        return 0

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set.")
    client = _create_genai_client(api_key)

    triage_model = resolve_triage_model()
    triage_schema = strip_schema_constraints(TriageSelectionResponse.model_json_schema())
    triage_schema["additionalProperties"] = False
    selected: list[dict[str, str]] = []
    triaged_ok: list[dict[str, str]] = []
    quota_exhausted = False
    total_chunks = (len(rss_candidates) + TRIAGE_CHUNK_SIZE - 1) // TRIAGE_CHUNK_SIZE
    for i in range(total_chunks):
        chunk = rss_candidates[i * TRIAGE_CHUNK_SIZE : (i + 1) * TRIAGE_CHUNK_SIZE]
        try:
            raw_json, _ = call_gemini_with_retry_and_fallback(
                client,
                "당신은 피지컬 AI 뉴스의 1차 선별만 수행하는 엄격한 분류기입니다. idx 정수 목록만 JSON으로 반환하십시오.",
                build_triage_prompt(active_story_keys, chunk),
                triage_schema,
                models=[triage_model],
                max_output_tokens=1024,
            )
            triaged_ok.extend(chunk)
            parsed = TriageSelectionResponse.model_validate_json(raw_json) if raw_json else TriageSelectionResponse()
            for idx in sorted(set(parsed.selected_indices)):
                if 0 <= idx < len(chunk):
                    selected.append(chunk[idx])
        except QuotaExhaustedError:
            quota_exhausted = True
            break
        except Exception as exc:
            if not is_retryable_api_error(exc):
                raise

    candidates: list[PhysicalNewsItem] = []
    draft_model = "none"
    succeeded_urls: set[str] = set()
    failed_urls: set[str] = set()
    failed_batches = 0
    consecutive_failures = 0
    run_start = time.monotonic()
    if selected:
        is_gemma_backfill = bool(is_backfill and resolve_model_chain()[0].startswith("gemma"))
        batch_size = DRAFT_GEMMA_BATCH_SIZE if is_gemma_backfill else DRAFT_MEGA_BATCH_SIZE
        gemma_interval = GEMMA_BACKFILL_CALL_INTERVAL_SECONDS if is_gemma_backfill else None
        budget_sec = 2100 if is_gemma_backfill else (1320 if is_backfill else MAX_RUN_SECONDS)
        enriched = enrich_selected_candidates_with_body(
            selected, max_chars=1200 if is_gemma_backfill else 2500
        )
        for cand in enriched:
            src_name = str(cand.get("source_name", "")).strip()
            if src_name:
                for u in (str(cand.get("url", "")).strip(), str(cand.get("rss_url", "")).strip()):
                    if u:
                        candidate_source_by_url[u] = src_name
        schema = strip_schema_constraints(PhysicalNewsBatchResponse.model_json_schema())
        total_batches = (len(enriched) + batch_size - 1) // batch_size
        for i in range(total_batches):
            chunk = enriched[i * batch_size : (i + 1) * batch_size]
            chunk_urls = {
                u
                for c in chunk
                for u in (str(c.get("url", "")).strip(), str(c.get("rss_url", "")).strip())
                if u
            }
            if time.monotonic() - run_start > budget_sec:
                print(
                    f"[TimeGuard] Budget {budget_sec}s exceeded at batch {i + 1}/{total_batches}; keeping remaining URLs unseen.",
                    flush=True,
                )
                for rem_cand in enriched[i * batch_size :]:
                    for u in (str(rem_cand.get("url", "")).strip(), str(rem_cand.get("rss_url", "")).strip()):
                        if u:
                            failed_urls.add(u)
                break
            print(f"[Draft] Stage 2 batch {i + 1}/{total_batches} ({len(chunk)} candidates, gemma_safe={is_gemma_backfill})", flush=True)
            try:
                raw_json, draft_model = call_gemini_with_retry_and_fallback(
                    client,
                    "당신은 피지컬 AI 소식만 엄선해 카드 한 장으로 압축하는 중립적 리서치 에디터입니다. 모든 문장은 '~습니다.', '~입니다.' 격식체로 작성하십시오.",
                    build_prompt(
                        args.lookback_days,
                        active_story_keys,
                        chunk,
                        target_month=target_month,
                        start_date=start_date,
                        end_date=end_date,
                    ),
                    schema,
                    max_output_tokens=8192,
                    gemma_min_interval=gemma_interval,
                )
                payload = json.loads(raw_json) if raw_json else {}
                for raw_item in payload.get("items", []) if isinstance(payload, dict) else []:
                    if not bind_grounded_source_url(raw_item, chunk):
                        continue
                    try:
                        candidates.append(PhysicalNewsItem.model_validate(raw_item))
                    except ValidationError as exc:
                        print(f"[SKIP invalid schema] {exc}", flush=True)
                succeeded_urls.update(chunk_urls)
                consecutive_failures = 0
            except Exception as exc:
                if not (isinstance(exc, QuotaExhaustedError) or is_retryable_api_error(exc) or is_bad_request_error(exc)):
                    raise
                failed_batches += 1
                consecutive_failures += 1
                failed_urls.update(chunk_urls)
                print(
                    f"[BatchSkip] Stage 2 batch {i + 1}/{total_batches} failed "
                    f"(consecutive={consecutive_failures}/3, {type(exc).__name__}): {str(exc)[:180]}",
                    flush=True,
                )
                if consecutive_failures >= 3:
                    quota_exhausted = True
                    for rem_cand in enriched[(i + 1) * batch_size :]:
                        for u in (str(rem_cand.get("url", "")).strip(), str(rem_cand.get("rss_url", "")).strip()):
                            if u:
                                failed_urls.add(u)
                    print("[CircuitBreaker] 3 consecutive batch failures; stopping early to preserve remaining URLs.", flush=True)
                    break

    index_payload = json.loads(INDEX_DATA_PATH.read_text(encoding="utf-8")) if INDEX_DATA_PATH.exists() else {"items": []}
    index_items: list[dict[str, Any]] = index_payload.setdefault("items", [])
    existing_ids = {str(e.get("id", "")) for e in index_items}
    existing_urls = {str(e.get("source_url", "")) for e in index_items}
    known_tags = load_topic_tags()
    tags_before = list(known_tags)
    created = 0

    for item in candidates:
        item.title = normalize_official_company_names(item.title)
        item.summary = normalize_official_company_names(enforce_formal_korean_style(item.summary))
        item.takeaway = normalize_official_company_names(enforce_formal_korean_style(item.takeaway))
        if item.item_id in reported_map or item.item_id in existing_ids or item.source_url in existing_urls:
            continue
        if not is_clean_item(item):
            continue
        is_followup = False
        if item.story_key in active_story_keys:
            if not item.is_material_followup or item.followup_type not in ("양산·출시", "실증·상용화", "안전규제"):
                continue
            is_followup = True
        display_title = f"[후속] {item.title}" if (is_followup and not item.title.startswith("[후속]")) else item.title
        clean_topic = normalize_single_topic(item.topic, known_tags)
        reported_map[item.item_id] = {
            "story_key": item.story_key, "domain": item.domain, "title": display_title,
            "published_date": item.published_date, "source_url": item.source_url, "recorded_at": now_iso,
        }
        active_story_keys.append(item.story_key)
        index_items.insert(0, {
            "id": item.item_id, "title": display_title, "original_title": strip_publisher_suffix(item.original_title, item.source_name, item.source_url),
            "date": item.published_date, "domain": item.domain, "region": item.region, "source_type": item.source_type,
            "topic": clean_topic, "summary": item.summary, "takeaway": item.takeaway,
            "source_name": normalize_publisher_name(
                candidate_source_by_url.get(item.source_url, item.source_name),
                item.source_url,
            ),
            "source_url": item.source_url, "is_followup": is_followup,
        })
        existing_ids.add(item.item_id)
        existing_urls.add(item.source_url)
        seen_urls[item.source_url] = now_iso
        created += 1
        print(f"[CREATED] {item.item_id} ({item.domain})", flush=True)

    seen_added = 0
    selected_url_set = {str(c.get("url", "")).strip() for c in selected if str(c.get("url", "")).strip()}
    rejected_urls = {
        str(c.get("url", "")).strip()
        for c in triaged_ok
        if str(c.get("url", "")).strip() and str(c.get("url", "")).strip() not in selected_url_set
    }
    urls_to_mark: set[str] = set()
    urls_to_mark.update(succeeded_urls)
    if succeeded_urls or (triaged_ok and not selected):
        urls_to_mark.update(rejected_urls)
    urls_to_mark.difference_update(failed_urls)
    for u in urls_to_mark:
        if u and u not in seen_urls:
            seen_urls[u] = now_iso
            seen_added += 1

    if known_tags != tags_before:
        TOPIC_TAGS_PATH.write_text(json.dumps({"tags": known_tags}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if created > 0:
        REPORTED_PATH.write_text(json.dumps(reported_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        INDEX_DATA_PATH.write_text(json.dumps(index_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    elif seen_added > 0 or pruned_changed:
        REPORTED_PATH.write_text(json.dumps(reported_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(
        f"[Summary] triage={triage_model} draft={draft_model} triaged={len(triaged_ok)} "
        f"selected={len(selected)} created={created} seen_added={seen_added} "
        f"failed_batches={failed_batches} failed_urls={len(failed_urls)} "
        f"quota_exhausted={str(quota_exhausted).lower()}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
