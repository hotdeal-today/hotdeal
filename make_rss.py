#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
hotdeal-today.github.io/hotdeal  →  /rss.xml 생성기

index.html 한 페이지에 상품 카드가 모두 들어 있는 구조라, 카드 목록을 읽어
RSS 2.0(최신 50건)을 만든다. 새 상품이 index.html 에 반영된 뒤 이 스크립트를
다시 돌리면 rss.xml 이 갱신된다(.github/workflows/rss.yml 이 push 때 자동 실행).

사용법
  python3 make_rss.py            # index.html → rss.xml
  python3 make_rss.py --check    # rss.xml 이 최신 상태인지만 검사
"""

import html
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
INDEX = ROOT / "index.html"
RSS = ROOT / "rss.xml"

SITE = "https://hotdeal-today.github.io/hotdeal"
BRAND = "오늘의 핫딜 BEST"
DESC = ("토스 선착순 특가·쿠팡 골드박스·코스트코·지마켓 큐레이터 특가까지, "
        "오늘 실제로 살 수 있는 최저가 상품을 한 페이지에 모은 인포투데이 핫딜입니다.")
KST = timezone(timedelta(hours=9))
LIMIT = 50

CARD_RE = re.compile(
    r'<(?:div|article) class="card"[^>]*>(.*?)(?=<(?:div|article) class="card"|<h2 class="sec'
    r'|<section class="sec|</body>)', re.S)
SEC_RE = re.compile(r'<h2 class="sec[^"]*"(?:[^>]*?)>(.*?)</h2>', re.S)
NEWSEC_RE = re.compile(
    r'<section class="sec" id="s-([a-z\-]+)"[^>]*>'
    r'(?:<a id="([^"]+)"[^>]*></a>)?\s*<div class="shead"><span class="em">[^<]*</span>'
    r'<div class="st"><h2>(.*?)</h2>', re.S)
ID_RE = re.compile(r'\bid="([^"]+)"')
NAME_RE = re.compile(r'<p class="name">(.*?)</p>|<a class="nm"[^>]*>(.*?)</a>|<span class="nm">(.*?)</span>', re.S)
PRICE_RE = re.compile(r'<p class="price">(.*?)</p>|<div class="pr">(.*?)</div>', re.S)
ORIG_RE = re.compile(r'<span class="orig">(.*?)</span>|<s>(.*?)</s>', re.S)
DISC_RE = re.compile(r'<span class="(?:disc|bd-disc)">(.*?)</span>', re.S)
REVIEW_RE = re.compile(r'<span class="(?:review|rt)">(.*?)</span>', re.S)
BUY_RE = re.compile(r'<a class="(?:btn buy|buy)" href="([^"]+)"', re.S)

def clean(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def last_write_time():
    """index.html 최근 커밋 시각(KST). git 이 없으면 파일 수정 시각."""
    try:
        out = subprocess.run(
            ["git", "log", "-1", "--format=%cI", "--", "index.html"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=15).stdout.strip()
        if out:
            dt = datetime.fromisoformat(out.replace("Z", "+00:00")).astimezone(KST)
            # 같은 날 여러 번 돌려도 결과가 같도록 그날 07:00 로 고정한다.
            return dt.replace(hour=7, minute=0, second=0, microsecond=0)
    except Exception:  # noqa: BLE001
        pass
    dt = datetime.fromtimestamp(INDEX.stat().st_mtime, KST)
    return dt.replace(hour=7, minute=0, second=0, microsecond=0)


def collect():
    """문서 순서대로 (section_title, section_anchor, name, price, orig, disc, review, buy)."""
    text = INDEX.read_text(encoding="utf-8")
    sections = []
    # 예전 마크업: <h2 class="sec" id="...">
    for m in SEC_RE.finditer(text):
        tag_start = text.rfind("<", 0, m.start(1))
        head_tag = text[tag_start:m.end()]
        sid = ID_RE.search(head_tag)
        title = clean(re.sub(r'<span[^>]*>.*?</span>', "", m.group(1), flags=re.S))
        sections.append((m.start(), title, sid.group(1) if sid else ""))
    # 2026-12-14 개편 마크업: <section class="sec" id="s-toss"> … <h2>토스</h2>
    for m in NEWSEC_RE.finditer(text):
        title = clean(m.group(3))
        anchor = m.group(2) or ("s-" + m.group(1))
        sections.append((m.start(), title, anchor))
    sections.sort()

    def section_of(pos):
        cur = ("최신 핫딜", "")
        for start, title, sid in sections:
            if start <= pos:
                cur = (title, sid)
            else:
                break
        return cur

    out = []
    for m in CARD_RE.finditer(text):
        chunk = m.group(1)
        nm = NAME_RE.search(chunk)
        name = next((g for g in (nm.groups() if nm else ()) if g), None) if nm else None
        if not name:
            continue
        title, sid = section_of(m.start())
        price_html = PRICE_RE.search(chunk)
        price = orig = ""
        if price_html:
            raw = next((g for g in price_html.groups() if g), "")
            orig_m = ORIG_RE.search(raw)
            orig = clean(next((g for g in orig_m.groups() if g), "")) if orig_m else ""
            price = clean(ORIG_RE.sub("", raw))
        disc = DISC_RE.search(chunk)
        review = REVIEW_RE.search(chunk)
        buy = BUY_RE.search(chunk)
        out.append({
            "section": title,
            "sid": sid,
            "name": clean(name),
            "price": price,
            "orig": orig,
            "disc": clean(disc.group(1)) if disc else "",
            "review": clean(review.group(1)) if review else "",
            "buy": html.unescape(buy.group(1)) if buy else "",
        })
    return out


def esc(text):
    return html.escape(str(text or ""), quote=True)


def build(items):
    stamp = last_write_time()
    rows = []
    for idx, it in enumerate(items[:LIMIT]):
        dt = stamp - timedelta(minutes=idx)
        link = f"{SITE}/" + (f"#{it['sid']}" if it["sid"] else "")
        bits = []
        if it["section"]:
            bits.append(it["section"])
        if it["price"]:
            bits.append(("할인가 " + it["price"]) + (f" (정가 {it['orig']})" if it["orig"] else ""))
        if it["disc"]:
            bits.append(it["disc"] + " 할인")
        if it["review"]:
            bits.append(it["review"])
        desc = " · ".join(bits)
        guid = f"{SITE}/rss/{idx + 1}"
        rows.append(
            "<item>"
            f"<title>{esc(it['name'])}</title>"
            f"<link>{esc(link)}</link>"
            f'<guid isPermaLink="false">{esc(guid)}</guid>'
            f"<pubDate>{dt.strftime('%a, %d %b %Y %H:%M:%S +0900')}</pubDate>"
            f"<category>{esc(it['section'] or '핫딜')}</category>"
            f"<description>{esc(desc)}</description>"
            "</item>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">\n'
        "<channel>"
        f"<title>{esc(BRAND)}</title>"
        f"<link>{SITE}/</link>"
        f'<atom:link href="{SITE}/rss.xml" rel="self" type="application/rss+xml"/>'
        f"<description>{esc(DESC)}</description>"
        "<language>ko-KR</language>"
        f"<lastBuildDate>{stamp.strftime('%a, %d %b %Y %H:%M:%S +0900')}</lastBuildDate>"
        f"<copyright>{esc(BRAND)}</copyright>"
        + "".join(rows)
        + "</channel></rss>\n"
    )


def main():
    if not INDEX.exists():
        print("index.html 없음")
        return 1
    items = collect()
    if not items:
        print("상품 카드를 찾지 못했습니다.")
        return 1
    text = build(items)
    if "--check" in sys.argv:
        old = RSS.read_text(encoding="utf-8") if RSS.exists() else ""
        ok = old == text
        print("rss.xml " + ("최신" if ok else "갱신 필요") + f" (상품 {len(items)}개 감지)")
        return 0 if ok else 1
    RSS.write_text(text, encoding="utf-8")
    print(f"rss.xml 생성: 상품 {len(items)}개 감지 / RSS {min(len(items), LIMIT)}건 / {len(text):,} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
