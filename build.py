"""Гадаадын мэдээг татаж, монгол хураангуй хийж, статик сайт үүсгэнэ.

Ажиллуулах:
    python build.py            # RSS татах + Claude-аар хураангуйлах + сайт үүсгэх
    python build.py --demo     # API-гүйгээр жишээ өгөгдлөөр сайт үүсгэх
    python build.py --render   # шинэ мэдээ татахгүй, зөвхөн сайтыг дахин үүсгэх
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).parent
DATA_FILE = ROOT / "data" / "articles.json"
SAMPLE_FILE = ROOT / "data" / "sample.json"
OUT_DIR = ROOT / "docs"  # GitHub Pages энэ хавтаснаас нийтэлнэ

MODEL = os.environ.get("NEWS_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("NEWS_EFFORT", "low")
MAX_NEW_PER_RUN = int(os.environ.get("MAX_NEW_PER_RUN", "25"))
MAX_PER_SOURCE = int(os.environ.get("MAX_PER_SOURCE", "6"))
KEEP_ARTICLES = int(os.environ.get("KEEP_ARTICLES", "500"))
SITE_TITLE = os.environ.get("SITE_TITLE", "Дэлхийн мэдээ")

CATEGORIES = ["Улс төр", "Эдийн засаг", "Дэлхий", "Шинжлэх ухаан", "Технологи",
              "Эрүүл мэнд", "Байгаль орчин", "Спорт", "Соёл", "Бусад"]

SYSTEM_PROMPT = f"""Чи олон улсын мэдээний редактор. Англи хэлээр ирсэн мэдээг монгол уншигчдад зориулж
товч, үнэн зөв, төвийг сахисан хураангуй болгоно.

Дүрэм:
- Зөвхөн өгөгдсөн текстэд байгаа баримтыг ашигла. Нэмж таамаглах, үнэлгээ өгөхгүй.
- Бүтэн орчуулга бүү хий: эх текстийг өгүүлбэр өгүүлбэрээр давтахгүй, өөрийн үгээр хураангуйл.
- Кирилл монгол бичгээр, албан ёсны мэдээний хэв маягаар бич.
- Хүн, газар, байгууллагын нэрийг монголд түгээмэл хэлбэрээр бич (жишээ нь: United Nations -> НҮБ).
- Эх сурвалжийн нэрийг (BBC, Al Jazeera гэх мэт) хураангуйд бүү дурд, энэ нь сайт дээр тусад нь харагдана.
- title: 12 үгээс ихгүй гарчиг.
- summary: 3-5 өгүүлбэр, 90 үгээс ихгүй.
- category: эдгээрийн нэг: {", ".join(CATEGORIES)}.
"""

SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "summary": {"type": "string"},
        "category": {"type": "string", "enum": CATEGORIES},
    },
    "required": ["title", "summary", "category"],
    "additionalProperties": False,
}


# ---------- өгөгдөл ----------

def load_articles() -> list[dict]:
    if DATA_FILE.exists():
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return []


def save_articles(articles: list[dict]) -> None:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps(articles, ensure_ascii=False, indent=1), encoding="utf-8")


def article_id(link: str) -> str:
    return hashlib.sha1(link.encode("utf-8")).hexdigest()[:12]


def strip_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


# ---------- RSS татах ----------

def fetch_new_items(sources: list[dict], known_ids: set[str]) -> list[dict]:
    import feedparser

    items = []
    for src in sources:
        try:
            feed = feedparser.parse(src["url"], agent="Mozilla/5.0 (news-summary-bot)")
        except Exception as e:  # noqa: BLE001
            print(f"[анхааруулга] {src['name']}: {e}", file=sys.stderr)
            continue
        count = 0
        for entry in feed.entries:
            link = entry.get("link")
            if not link:
                continue
            aid = article_id(link)
            if aid in known_ids:
                continue
            published = None
            for key in ("published_parsed", "updated_parsed"):
                if entry.get(key):
                    published = datetime(*entry[key][:6], tzinfo=timezone.utc).isoformat()
                    break
            items.append({
                "id": aid,
                "source_id": src["id"],
                "source_name": src["name"],
                "link": link,
                "orig_title": strip_html(entry.get("title", "")),
                "orig_text": strip_html(entry.get("summary", ""))[:3000],
                "published": published or datetime.now(timezone.utc).isoformat(),
            })
            count += 1
            if count >= MAX_PER_SOURCE:
                break
    items.sort(key=lambda x: x["published"], reverse=True)
    return items[:MAX_NEW_PER_RUN]


# ---------- Claude-аар хураангуйлах ----------

def summarize(client, item: dict) -> dict | None:
    user_text = (
        f"Эх сурвалж: {item['source_name']}\n"
        f"Гарчиг: {item['orig_title']}\n"
        f"Агуулга: {item['orig_text'] or '(зөвхөн гарчиг байна)'}"
    )
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=4000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=SYSTEM_PROMPT,
        output_config={
            "effort": EFFORT,
            "format": {"type": "json_schema", "schema": SUMMARY_SCHEMA},
        },
        messages=[{"role": "user", "content": user_text}],
    )
    if response.stop_reason == "refusal":
        print(f"[алгассан] {item['orig_title']}", file=sys.stderr)
        return None
    text = next((b.text for b in response.content if b.type == "text"), None)
    if not text:
        return None
    return json.loads(text)


def update(sources: list[dict]) -> None:
    import anthropic

    articles = load_articles()
    known = {a["id"] for a in articles}
    new_items = fetch_new_items(sources, known)
    print(f"Шинэ мэдээ: {len(new_items)}")
    if not new_items:
        return

    key = os.environ.get("ANTHROPIC_API_KEY", "").strip().strip('"').strip("'")
    if not key.startswith("sk-ant-") or not key.isascii() or any(c.isspace() for c in key):
        print("[алдаа] ANTHROPIC_API_KEY буруу хэлбэртэй байна: 'sk-ant-'-ээр эхэлсэн, "
              "зай болон монгол үсэггүй байх ёстой "
              f"(урт={len(key)}, sk-ant- эхлэл={key.startswith('sk-ant-')}, "
              f"ASCII={key.isascii()})", file=sys.stderr)
        return
    client = anthropic.Anthropic(api_key=key)
    added = 0
    for item in new_items:
        try:
            result = summarize(client, item)
        except anthropic.RateLimitError:
            print("[анхааруулга] хурдны хязгаар, дараагийн удаа үргэлжилнэ", file=sys.stderr)
            break
        except anthropic.APIStatusError as e:
            print(f"[алдаа] {item['link']}: {e.status_code}", file=sys.stderr)
            continue
        except anthropic.APIConnectionError as e:
            print(f"[алдаа] холболт: {e}", file=sys.stderr)
            break
        if not result:
            continue
        item.update(result)
        item["created"] = datetime.now(timezone.utc).isoformat()
        item.pop("orig_text", None)  # эх текстийг хадгалахгүй
        articles.append(item)
        added += 1
    articles.sort(key=lambda a: a["published"], reverse=True)
    save_articles(articles[:KEEP_ARTICLES])
    print(f"Нэмэгдсэн: {added}")


# ---------- сайт үүсгэх ----------

MN_MONTHS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12"]


def fmt_time(iso: str) -> str:
    dt = datetime.fromisoformat(iso).astimezone(timezone.utc)
    # Улаанбаатарын цаг (UTC+8)
    from datetime import timedelta
    ub = dt + timedelta(hours=8)
    return f"{ub.year}.{ub.month:02d}.{ub.day:02d} {ub.hour:02d}:{ub.minute:02d}"


def render(articles: list[dict], sources: list[dict]) -> None:
    env = Environment(loader=FileSystemLoader(ROOT / "templates"),
                      autoescape=select_autoescape(["html", "xml"]))
    env.filters["mntime"] = fmt_time
    OUT_DIR.mkdir(exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()

    used_cats = [c for c in CATEGORIES if any(a.get("category") == c for a in articles)]
    common = {"site_title": SITE_TITLE, "sources": sources, "categories": used_cats,
              "updated": now}

    pages = [("index.html", "Сүүлийн мэдээ", articles[:120], None)]
    for i, cat in enumerate(CATEGORIES):
        sel = [a for a in articles if a.get("category") == cat]
        if sel:
            pages.append((f"cat-{i}.html", cat, sel[:120], cat))
    tmpl = env.get_template("list.html")
    cat_links = {cat: f"cat-{CATEGORIES.index(cat)}.html" for cat in used_cats}
    for filename, heading, items, active in pages:
        (OUT_DIR / filename).write_text(
            tmpl.render(heading=heading, articles=items, active=active,
                        cat_links=cat_links, **common),
            encoding="utf-8")

    (OUT_DIR / "about.html").write_text(
        env.get_template("about.html").render(cat_links=cat_links, active="about", **common),
        encoding="utf-8")
    (OUT_DIR / "feed.xml").write_text(
        env.get_template("feed.xml").render(articles=articles[:50], **common),
        encoding="utf-8")
    (OUT_DIR / "style.css").write_text((ROOT / "static" / "style.css").read_text(encoding="utf-8"),
                                       encoding="utf-8")
    (OUT_DIR / ".nojekyll").write_text("")
    domain = os.environ.get("SITE_DOMAIN")
    if domain:
        (OUT_DIR / "CNAME").write_text(domain + "\n")
    print(f"Сайт үүслээ: {OUT_DIR} ({len(articles)} мэдээ)")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--demo", action="store_true", help="жишээ өгөгдлөөр")
    p.add_argument("--render", action="store_true", help="зөвхөн сайт үүсгэх")
    args = p.parse_args()

    sources = json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))
    if args.demo:
        articles = json.loads(SAMPLE_FILE.read_text(encoding="utf-8"))
    else:
        if not args.render:
            update(sources)
        articles = load_articles()
    render(articles, sources)


if __name__ == "__main__":
    main()
