#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Daily AI & GitHub Trending Morning Briefing Generator
Runs cleanly on GitHub Actions (Python 3.10+ stdlib only, zero external pip deps).
1. Fetches top rising GitHub open-source repositories (last 7 days + hot AI updates).
2. Fetches fresh AI & Tech headlines (Hacker News Algolia API, Hugging Face Daily Papers,
   OpenAI / TechCrunch / Verge / Solidot / OSChina RSS feeds).
3. Calls Google Gemini API (with automatic model fallback discovery if a model is retired!)
   to synthesize a crisp, structured Simplified Chinese morning briefing.
4. Saves dated archive docs/data/YYYY-MM-DD.json and updates docs/data/index.json.
"""

import datetime
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

BEIJING_TZ = datetime.timezone(datetime.timedelta(hours=8))
USER_AGENT = "DailyBriefingBot/1.0 (+https://github.com/RayR0209/daily-briefing)"

BLOCKED_KEYWORDS = [
    "uncensored", "nsfw", "18+", "adult", "porn", "hentai", "casino", "betting",
    "crack", "keygen", "cheat", "spoofer", "airdrop-bot", "permasigning", "mitnc",
]


def http_get_text(url: str, headers: dict | None = None, timeout: int = 12) -> str:
    hdrs = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        return raw.decode("utf-8", errors="replace")


def http_get_json(url: str, headers: dict | None = None, timeout: int = 12):
    txt = http_get_text(url, headers=headers, timeout=timeout)
    return json.loads(txt)


def strip_html(text: str) -> str:
    if not text:
        return ""
    s = html.unescape(text)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:360]


def is_clean_item(title: str, desc: str) -> bool:
    blob = f"{title} {desc}".lower()
    return not any(bad in blob for bad in BLOCKED_KEYWORDS)


# ==================== 1. GITHUB TRENDING REPOSITORIES ====================

def fetch_github_repos() -> list[dict]:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    since_7d = (now_utc - datetime.timedelta(days=7)).strftime("%Y-%m-%d")

    query = urllib.parse.quote(f"created:>={since_7d} stars:>40")
    url = f"https://api.github.com/search/repositories?q={query}&sort=stars&order=desc&per_page=28"

    repos = []
    seen = set()

    try:
        data = http_get_json(url, headers=headers, timeout=15)
        for item in data.get("items", []):
            full_name = item.get("full_name") or ""
            desc = (item.get("description") or "").strip()
            if not full_name or not desc or len(desc) < 12:
                continue
            if not is_clean_item(full_name, desc):
                continue
            if full_name in seen:
                continue
            seen.add(full_name)
            repos.append({
                "full_name": full_name,
                "url": item.get("html_url") or f"https://github.com/{full_name}",
                "description": desc[:240],
                "stars": int(item.get("stargazers_count") or 0),
                "language": item.get("language") or "Multi-lang",
                "topics": (item.get("topics") or [])[:4],
            })
            if len(repos) >= 12:
                break
    except Exception as exc:
        print(f"[warn] GitHub search failed: {exc}", file=sys.stderr)

    return repos


# ==================== 2. AI & TECH NEWS SOURCES ====================

def fetch_hn_stories() -> list[dict]:
    items = []
    since_ts = int((datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=36)).timestamp())
    url = (
        f"https://hn.algolia.com/api/v1/search?tags=story"
        f"&numericFilters=created_at_i>{since_ts},points>75&hitsPerPage=18"
    )
    try:
        data = http_get_json(url, timeout=12)
        for h in data.get("hits", []):
            title = (h.get("title") or "").strip()
            story_url = h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}"
            pts = h.get("points") or 0
            if title and is_clean_item(title, ""):
                items.append({
                    "source": "Hacker News",
                    "title": title,
                    "summary": f"HN 热度 {pts} 分讨论帖",
                    "url": story_url,
                })
    except Exception as exc:
        print(f"[warn] HN fetch failed: {exc}", file=sys.stderr)
    return items[:10]


def fetch_hf_papers() -> list[dict]:
    items = []
    try:
        data = http_get_json("https://huggingface.co/api/daily_papers?limit=6", timeout=12)
        if isinstance(data, list):
            for entry in data[:5]:
                paper = entry.get("paper") or {}
                pid = paper.get("id") or ""
                title = (entry.get("title") or paper.get("title") or "").strip()
                summary = strip_html(paper.get("summary") or "")
                if title and pid:
                    items.append({
                        "source": "Hugging Face Papers",
                        "title": title,
                        "summary": summary[:260],
                        "url": f"https://huggingface.co/papers/{pid}",
                    })
    except Exception as exc:
        print(f"[warn] HF papers fetch failed: {exc}", file=sys.stderr)
    return items


def fetch_rss_feed(source_name: str, rss_url: str, limit: int = 5) -> list[dict]:
    items = []
    try:
        xml_text = http_get_text(rss_url, timeout=10)
        root = ET.fromstring(xml_text)

        # Standard RSS 2.0 <item>
        for node in root.findall(".//item")[:limit]:
            title = (node.findtext("title") or "").strip()
            link = (node.findtext("link") or "").strip()
            desc = strip_html(node.findtext("description") or "")
            if title and link and is_clean_item(title, desc):
                items.append({
                    "source": source_name,
                    "title": title,
                    "summary": desc,
                    "url": link,
                })

        # Atom <entry> fallback
        if not items:
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            for node in root.findall(".//atom:entry", ns)[:limit]:
                title = (node.findtext("atom:title", default="", namespaces=ns) or "").strip()
                link_el = node.find("atom:link", ns)
                link = link_el.attrib.get("href", "").strip() if link_el is not None else ""
                desc = strip_html(
                    node.findtext("atom:summary", default="", namespaces=ns)
                    or node.findtext("atom:content", default="", namespaces=ns)
                )
                if title and link and is_clean_item(title, desc):
                    items.append({
                        "source": source_name,
                        "title": title,
                        "summary": desc,
                        "url": link,
                    })
    except Exception as exc:
        print(f"[warn] RSS {source_name} failed: {exc}", file=sys.stderr)
    return items


def collect_raw_news() -> list[dict]:
    feeds = [
        ("OpenAI News", "https://openai.com/news/rss.xml", 4),
        ("TechCrunch AI", "https://techcrunch.com/category/artificial-intelligence/feed/", 6),
        ("The Verge AI", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml", 5),
        ("Solidot 科技", "https://www.solidot.org/index.rss", 5),
        ("OSChina 开源资讯", "https://www.oschina.net/news/rss", 5),
    ]
    all_news = []
    for name, url, lim in feeds:
        all_news.extend(fetch_rss_feed(name, url, lim))
    all_news.extend(fetch_hn_stories())
    all_news.extend(fetch_hf_papers())
    return all_news


# ==================== 3. GEMINI AI CHINESE EDITORIAL SYNTHESIS ====================

def discover_available_flash_model(api_key: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models?pageSize=100&key={urllib.parse.quote(api_key)}"
    data = http_get_json(url, timeout=15)
    candidates = []
    for m in data.get("models", []):
        raw_name = m.get("name") or ""
        short = raw_name[7:] if raw_name.startswith("models/") else raw_name
        methods = m.get("supportedGenerationMethods") or []
        if not short.startswith("gemini"):
            continue
        if any(skip in short for skip in ("embedding", "tts", "image", "vision-only", "aqa")):
            continue
        if "generateContent" in methods:
            candidates.append(short)
    candidates.sort(reverse=True)
    # Prefer flash models for speed & generous free quota
    flash_ones = [c for c in candidates if "flash" in c]
    return flash_ones[0] if flash_ones else (candidates[0] if candidates else "gemini-3.5-flash-lite")


BRIEFING_RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "lead_summary": {"type": "STRING"},
        "ai_news": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "title": {"type": "STRING"},
                    "tag": {"type": "STRING"},
                    "summary": {"type": "STRING"},
                    "source": {"type": "STRING"},
                    "url": {"type": "STRING"},
                },
                "required": ["title", "tag", "summary", "source", "url"],
            },
        },
        "github_repos": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "full_name": {"type": "STRING"},
                    "url": {"type": "STRING"},
                    "stars": {"type": "INTEGER"},
                    "language": {"type": "STRING"},
                    "title_cn": {"type": "STRING"},
                    "highlights": {"type": "STRING"},
                },
                "required": ["full_name", "url", "stars", "language", "title_cn", "highlights"],
            },
        },
        "pick_of_the_day": {
            "type": "OBJECT",
            "properties": {
                "title": {"type": "STRING"},
                "reason": {"type": "STRING"},
                "url": {"type": "STRING"},
            },
            "required": ["title", "reason", "url"],
        },
    },
    "required": ["lead_summary", "ai_news", "github_repos", "pick_of_the_day"],
}


def sanitize_json_text(text_out: str) -> str:
    text_out = text_out.strip()
    if text_out.startswith("```"):
        text_out = re.sub(r"^```(?:json)?\s*", "", text_out)
        text_out = re.sub(r"\s*```$", "", text_out)
    # Remove any accidental trailing commas before } or ]
    text_out = re.sub(r",\s*([\]}])", r"\1", text_out)
    return text_out


def call_gemini_generate(api_key: str, model: str, prompt: str, use_schema: bool = True) -> dict:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{urllib.parse.quote(model)}:generateContent?key={urllib.parse.quote(api_key)}"
    )
    gen_cfg = {
        "temperature": 0.3,
        "maxOutputTokens": 8192,
        "responseMimeType": "application/json",
    }
    if use_schema:
        gen_cfg["responseSchema"] = BRIEFING_RESPONSE_SCHEMA

    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": gen_cfg,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": USER_AGENT},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=65) as resp:
        raw = json.loads(resp.read().decode("utf-8", errors="replace"))

    cand = raw["candidates"][0]
    parts = cand["content"]["parts"]
    text_out = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    cleaned = sanitize_json_text(text_out)
    return json.loads(cleaned)


def synthesize_with_gemini(date_str: str, raw_news: list[dict], raw_repos: list[dict]) -> tuple[dict | None, str]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("[info] No GEMINI_API_KEY set; using clean direct formatter.")
        return None, "direct"

    preferred_model = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"

    prompt = f"""你是资深科技主编，请根据下方实时抓取的原始资讯与 GitHub 飙升仓库数据，为读者编写 {date_str} 的《每日 AI 与 GitHub 热门早报》。
请严格只输出合法的 JSON 对象（不要加任何多余解释），JSON 结构如下：
{{
  "lead_summary": "用一句话（35~60字）凝练概括今天 AI 圈与开源界最值得关注的风向",
  "ai_news": [
    {{
      "title": "地道精炼的中文标题（保留关键模型/产品英文原名）",
      "tag": "分类短标签，如 大模型 / AI Agent / 开源前沿 / 硬件算力 / 行业动态",
      "summary": "2~3句干货中文解读：讲清楚发布了什么、核心技术/产品看点是什么、对开发者或普通用户有什么价值",
      "source": "媒体或来源名",
      "url": "对应原始链接（必须忠实使用输入数据中的真实 URL，严禁编造）"
    }}
  ],
  "github_repos": [
    {{
      "full_name": "owner/repo",
      "url": "真实 GitHub URL",
      "stars": 1234,
      "language": "主要语言",
      "title_cn": "一句话中文定位（如：单文件零依赖 AI 3D 渲染引擎）",
      "highlights": "2~3句中文介绍：它解决了什么痛点、有哪些让人眼前一亮的特性、适合谁去试用"
    }}
  ],
  "pick_of_the_day": {{
    "title": "今日最推荐点开一试的 1 个项目或热点名称",
    "reason": "2句话说明为什么今天最值得花 3 分钟看它",
    "url": "对应真实 URL"
  }}
}}

要求：
1. `ai_news` 精选 6 条最具含金量的 AI 与科技要闻（去重、过滤琐碎水文）。
2. `github_repos` 精选 5~6 个最有技术价值或创意的开源项目（过滤无聊/营销/违规项目）。
3. 所有 URL 和 stars 数字必须 100% 来自下方提供的原始数据，绝不虚构。

【原始资讯池】：
{json.dumps(raw_news[:28], ensure_ascii=False)}

【GitHub 飙升仓库池】：
{json.dumps(raw_repos[:12], ensure_ascii=False)}
"""

    attempts = [
        (preferred_model, True),
        (preferred_model, False),
        (None, True),
    ]
    for idx, (model_candidate, use_schema) in enumerate(attempts):
        model_to_use = model_candidate or discover_available_flash_model(api_key)
        try:
            print(f"[info] Synthesizing briefing via Gemini model: {model_to_use} (schema={use_schema})")
            result = call_gemini_generate(api_key, model_to_use, prompt, use_schema=use_schema)
            if isinstance(result, dict) and result.get("ai_news") and result.get("github_repos"):
                return result, model_to_use
        except urllib.error.HTTPError as he:
            print(f"[warn] Gemini HTTP {he.code} on {model_to_use} (schema={use_schema}): {he.reason}", file=sys.stderr)
            if he.code == 404 and idx == 0:
                # Model retired/unavailable -> jump straight to auto-discovery
                continue
            if he.code in (401, 403, 429):
                break
        except Exception as exc:
            print(f"[warn] Gemini synthesis error on {model_to_use} (schema={use_schema}): {exc}", file=sys.stderr)
            continue

    return None, "fallback"


def build_fallback_briefing(raw_news: list[dict], raw_repos: list[dict]) -> dict:
    ai_news = []
    seen_titles = set()
    for n in raw_news:
        t = n["title"]
        if t in seen_titles:
            continue
        seen_titles.add(t)
        ai_news.append({
            "title": t,
            "tag": n["source"],
            "summary": n["summary"] or "点击来源链接查看完整原文报道。",
            "source": n["source"],
            "url": n["url"],
        })
        if len(ai_news) >= 6:
            break

    gh_repos = []
    for r in raw_repos[:6]:
        gh_repos.append({
            "full_name": r["full_name"],
            "url": r["url"],
            "stars": r["stars"],
            "language": r["language"],
            "title_cn": f"{r['language']} 热门开源项目",
            "highlights": r["description"],
        })

    top_pick_url = gh_repos[0]["url"] if gh_repos else (ai_news[0]["url"] if ai_news else "https://github.com/trending")
    top_pick_title = gh_repos[0]["full_name"] if gh_repos else (ai_news[0]["title"] if ai_news else "GitHub Trending")

    return {
        "lead_summary": "今日全球 AI 社区与 GitHub 开源生态最新热点速览。",
        "ai_news": ai_news,
        "github_repos": gh_repos,
        "pick_of_the_day": {
            "title": top_pick_title,
            "reason": "近期社区星标增长迅速的代表性项目，值得点开仓库主页了解架构与用法。",
            "url": top_pick_url,
        },
    }


def main() -> int:
    root_dir = Path(__file__).resolve().parent.parent
    data_dir = root_dir / "docs" / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    now_bj = datetime.datetime.now(BEIJING_TZ)
    date_str = now_bj.strftime("%Y-%m-%d")
    time_str = now_bj.strftime("%Y-%m-%d %H:%M")

    print(f"[info] Generating Daily Briefing for {date_str} (Beijing Time: {time_str})...")
    raw_repos = fetch_github_repos()
    raw_news = collect_raw_news()
    print(f"[info] Collected {len(raw_news)} raw news items and {len(raw_repos)} GitHub repos.")

    synthesized, engine_used = synthesize_with_gemini(date_str, raw_news, raw_repos)
    if not synthesized:
        synthesized = build_fallback_briefing(raw_news, raw_repos)

    edition = {
        "date": date_str,
        "generated_at": f"{time_str} (UTC+8)",
        "engine": engine_used,
        "lead_summary": synthesized.get("lead_summary", ""),
        "ai_news": synthesized.get("ai_news", [])[:6],
        "github_repos": synthesized.get("github_repos", [])[:6],
        "pick_of_the_day": synthesized.get("pick_of_the_day") or {},
    }

    dated_file = data_dir / f"{date_str}.json"
    dated_file.write_text(json.dumps(edition, ensure_ascii=False, indent=2), encoding="utf-8")

    # Collect all available archive dates (newest first, up to 90 days listed in selector)
    dates = sorted(
        [p.stem for p in data_dir.glob("20*.json") if re.match(r"^\d{4}-\d{2}-\d{2}$", p.stem)],
        reverse=True,
    )

    manifest = {
        "updated_at": edition["generated_at"],
        "latest_date": date_str,
        "dates": dates[:90],
        "latest": edition,
    }
    (data_dir / "index.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ok] Wrote {dated_file.name} and index.json ({len(dates)} archive editions).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
