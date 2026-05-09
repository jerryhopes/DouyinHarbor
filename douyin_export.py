#!/usr/bin/env python3
"""
Interactive exporter for videos on any Douyin user homepage.

All text files are read and written as UTF-8. Cookies are read from the
Playwright-controlled Chrome profile at runtime and are never printed.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener, urlopen

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

import douyin_web_client as dy
from extract_audio import collect_videos, extract_one, find_ffmpeg


DEFAULT_CONFIG = {
    "user_url": "",
    "chrome_user_data_dir": "chrome-profile",
    "download_dir": "downloads",
    "audio_dir": "audio",
    "scope": "all",
    "selection_file": "selected.txt",
    "export": "video-audio",
    "audio_format": "m4a",
    "max_items": 0,
    "delay": 0.3,
    "use_proxy": False,
    "max_rounds": 180,
    "stable_rounds": 12,
    "scroll_pixels": 3600,
    "delay_ms": 1600,
}


class ExportError(RuntimeError):
    pass


VIDEO_ID_RE = re.compile(r"/(?:video|note)/(\d+)")


def safe_filename(value: str, fallback: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")
    if not cleaned:
        return fallback
    return cleaned[:120]


def url_from_url_list(value: Any) -> str | None:
    if not isinstance(value, dict):
        return None
    urls = value.get("url_list") or value.get("urlList")
    if isinstance(urls, list):
        for url in urls:
            if isinstance(url, str) and url.startswith("http"):
                return url
    url = value.get("url")
    if isinstance(url, str) and url.startswith("http"):
        return url
    return None


def item_direct_video_url(item: dict[str, Any]) -> str | None:
    video = item.get("video")
    if not isinstance(video, dict):
        return None

    bit_rates = video.get("bit_rate") or video.get("bitRate")
    if isinstance(bit_rates, list):
        ordered = sorted(
            [rate for rate in bit_rates if isinstance(rate, dict)],
            key=lambda rate: int(rate.get("bit_rate") or rate.get("bitRate") or 0),
            reverse=True,
        )
        for rate in ordered:
            url = url_from_url_list(rate.get("play_addr") or rate.get("playAddr"))
            if url:
                return url

    for key in ("play_addr", "playAddr"):
        url = url_from_url_list(video.get(key))
        if url:
            return url
    return None


@dataclass
class ExportOptions:
    user_url: str
    chrome_user_data_dir: Path
    download_dir: Path
    audio_dir: Path
    scope: str
    selection: str | None
    export: str
    audio_format: str
    max_items: int
    delay: float
    use_proxy: bool
    max_rounds: int
    stable_rounds: int
    scroll_pixels: int
    delay_ms: int
    yes: bool
    dry_run: bool


def load_raw_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        return dict(DEFAULT_CONFIG)
    with path.open("r", encoding="utf-8") as file:
        loaded = json.load(file)
    raw = dict(DEFAULT_CONFIG)
    if isinstance(loaded, dict):
        for key, value in loaded.items():
            if key != "cookies":
                raw[key] = value
    return raw


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="交互式导出任意抖音用户主页视频。")
    parser.add_argument("-c", "--config", default="config.json", help="配置文件路径，默认 config.json")
    parser.add_argument("--user-url", help="抖音用户主页链接")
    parser.add_argument("--chrome-user-data-dir", help="项目专用 Chrome 用户目录，默认 chrome-profile")
    parser.add_argument("--download-dir", help="视频输出根目录，默认 downloads")
    parser.add_argument("--audio-dir", help="音频输出根目录，默认 audio")
    parser.add_argument("--scope", choices=("all", "selected"), help="下载范围：all 或 selected")
    parser.add_argument("--selection", help="指定视频：selected.txt 路径，或直接粘贴的视频链接/ID")
    parser.add_argument("--export", choices=("video", "video-audio"), help="导出方式")
    parser.add_argument("--audio-format", choices=("m4a", "mp3"), help="音频格式，默认 m4a")
    parser.add_argument("--max-items", type=int, help="最多下载数量，0 表示不限")
    parser.add_argument("--delay", type=float, help="每个下载之间的间隔秒数")
    parser.add_argument("--max-rounds", type=int, help="最大滚动轮数")
    parser.add_argument("--stable-rounds", type=int, help="连续无新增多少轮后停止")
    parser.add_argument("--dry-run", action="store_true", help="只采集和审核，不下载")
    parser.add_argument("-y", "--yes", action="store_true", help="非交互确认，直接开始")
    return parser.parse_args()


def choose(prompt: str, choices: dict[str, str], default_key: str) -> str:
    while True:
        print(prompt)
        for key, label in choices.items():
            suffix = "（默认）" if key == default_key else ""
            print(f"  {key}. {label}{suffix}")
        answer = input("> ").strip() or default_key
        if answer in choices:
            return choices[answer]
        print("请输入有效选项。")


def prompt_required(prompt: str, default: str = "") -> str:
    while True:
        suffix = f"（默认：{default}）" if default else ""
        value = input(f"{prompt}{suffix}\n> ").strip() or default
        if value:
            return value
        print("这个值不能为空。")


def build_options(args: argparse.Namespace) -> ExportOptions:
    raw = load_raw_config(Path(args.config))
    user_url = args.user_url or str(raw.get("user_url") or "")
    scope = args.scope or str(raw.get("scope") or "all")
    export = args.export or str(raw.get("export") or "video-audio")
    selection = args.selection
    if selection is None and raw.get("selection_file"):
        selection = str(raw.get("selection_file"))
    if selection is None:
        selection = "selected.txt"

    interactive = not args.yes and (not args.user_url or not args.scope or not args.export)

    if interactive:
        print("抖音主页视频导出")
        print("提示：首次运行会打开项目专用 Chrome；请在打开的窗口里登录抖音。")
        user_url = prompt_required("请输入抖音用户主页链接", user_url)
        scope = choose("请选择下载范围", {"1": "all", "2": "selected"}, "1")
        if scope == "selected":
            selection = prompt_required("请输入 selected.txt 路径，或直接粘贴视频链接/ID", selection or "selected.txt")
        export = choose("请选择导出方式", {"1": "video", "2": "video-audio"}, "2")

    if not user_url:
        raise ExportError("请提供抖音用户主页链接。")
    if scope not in ("all", "selected"):
        raise ExportError("scope 只能是 all 或 selected。")
    if export not in ("video", "video-audio"):
        raise ExportError("export 只能是 video 或 video-audio。")
    if scope == "selected" and not selection:
        raise ExportError("选择指定视频时必须提供 --selection。")

    return ExportOptions(
        user_url=user_url,
        chrome_user_data_dir=Path(args.chrome_user_data_dir or raw.get("chrome_user_data_dir") or "chrome-profile"),
        download_dir=Path(args.download_dir or raw.get("download_dir") or "downloads"),
        audio_dir=Path(args.audio_dir or raw.get("audio_dir") or "audio"),
        scope=scope,
        selection=selection,
        export=export,
        audio_format=str(args.audio_format or raw.get("audio_format") or "m4a"),
        max_items=int(args.max_items if args.max_items is not None else raw.get("max_items") or 0),
        delay=float(args.delay if args.delay is not None else raw.get("delay") or 0.3),
        use_proxy=bool(raw.get("use_proxy", False)),
        max_rounds=int(args.max_rounds if args.max_rounds is not None else raw.get("max_rounds") or 180),
        stable_rounds=int(args.stable_rounds if args.stable_rounds is not None else raw.get("stable_rounds") or 12),
        scroll_pixels=int(raw.get("scroll_pixels") or 3600),
        delay_ms=int(raw.get("delay_ms") or 1600),
        yes=args.yes,
        dry_run=args.dry_run,
    )


def cookie_header(cookies: list[dict[str, Any]]) -> str:
    parts = []
    for cookie in cookies:
        name = cookie.get("name")
        value = cookie.get("value")
        if name and value is not None:
            parts.append(f"{name}={value}")
    return "; ".join(parts)


def has_login_cookie(cookies: list[dict[str, Any]]) -> bool:
    names = {str(cookie.get("name") or "") for cookie in cookies}
    return bool({"sessionid", "sid_tt", "sid_guard"} & names)


def normalize_harvest_item(raw: dict[str, Any]) -> dict[str, str] | None:
    url = str(raw.get("url") or "")
    match = VIDEO_ID_RE.search(url)
    if not match:
        return None

    aweme_id = match.group(1)
    title = str(raw.get("title") or "").strip()
    title = re.sub(r"\s+", " ", title)[:120]
    return {
        "aweme_id": aweme_id,
        "url": f"https://www.douyin.com/video/{aweme_id}",
        "title": title,
    }


def merge_items(items: dict[str, dict[str, str]], new_items: list[dict[str, Any]]) -> int:
    added = 0
    for raw in new_items:
        item = normalize_harvest_item(raw)
        if not item:
            continue
        aweme_id = item["aweme_id"]
        if aweme_id not in items:
            items[aweme_id] = item
            added += 1
        elif item.get("title") and not items[aweme_id].get("title"):
            items[aweme_id]["title"] = item["title"]
    return added


def load_existing_manifest(path: Path) -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)
    if isinstance(data, dict):
        entries = data.get("items") or []
    elif isinstance(data, list):
        entries = data
    else:
        entries = []

    items: dict[str, dict[str, str]] = {}
    for entry in entries:
        if isinstance(entry, dict):
            item = normalize_harvest_item(entry)
            if item:
                items[item["aweme_id"]] = item
    return items


def save_raw_manifest(path: Path, user_url: str, items: dict[str, dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = list(items.values())
    payload = {
        "source_url": user_url,
        "count": len(ordered),
        "items": ordered,
    }
    with path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)


def progress_line(count: int, expected: int, added: int, stable: int, stable_limit: int) -> None:
    target = f"/{expected}" if expected else ""
    print(
        f"\r已采集 {count}{target} 个作品，本轮新增 {added}，连续无新增 {stable}/{stable_limit}",
        end="",
        flush=True,
    )


def scroll_page(page: Any, pixels: int) -> None:
    page.mouse.wheel(0, pixels)
    page.evaluate(
        """(pixels) => {
            window.scrollBy(0, pixels);
            const elements = Array.from(document.querySelectorAll('*'));
            const scrollables = elements
                .filter((el) => {
                    const style = window.getComputedStyle(el);
                    const canScroll = el.scrollHeight > el.clientHeight + 80;
                    return canScroll && !['hidden', 'clip'].includes(style.overflowY);
                })
                .sort((a, b) => (b.scrollHeight - b.clientHeight) - (a.scrollHeight - a.clientHeight))
                .slice(0, 8);
            for (const el of scrollables) {
                el.scrollTop += pixels;
            }
        }""",
        pixels,
    )


def page_scroll_fingerprint(page: Any) -> str:
    return page.evaluate(
        """() => {
            const elements = Array.from(document.querySelectorAll('*'));
            const scrollables = elements
                .filter((el) => el.scrollHeight > el.clientHeight + 80)
                .sort((a, b) => (b.scrollHeight - b.clientHeight) - (a.scrollHeight - a.clientHeight))
                .slice(0, 8)
                .map((el) => `${el.tagName}:${el.scrollTop}:${el.scrollHeight}:${el.clientHeight}`);
            return [
                window.scrollY,
                document.documentElement.scrollTop,
                document.documentElement.scrollHeight,
                document.body ? document.body.scrollTop : 0,
                document.body ? document.body.scrollHeight : 0,
                ...scrollables,
            ].join('|');
        }"""
    )


def ensure_login(context: Any, page: Any) -> None:
    cookies = context.cookies("https://www.douyin.com")
    if has_login_cookie(cookies):
        return
    print("未检测到登录态。请在打开的 Chrome 窗口中登录抖音，完成后回到这里按 Enter 继续。")
    input("> ")
    page.reload(wait_until="domcontentloaded", timeout=60000)
    cookies = context.cookies("https://www.douyin.com")
    if not has_login_cookie(cookies):
        print("仍未检测到常见登录 cookie，将继续尝试；如果后续详情获取失败，请重新登录后再运行。")


def launch_context(playwright: Any, user_data_dir: Path) -> Any:
    user_data_dir.mkdir(parents=True, exist_ok=True)
    args = ["--no-first-run", "--no-default-browser-check"]
    try:
        return playwright.chromium.launch_persistent_context(
            str(user_data_dir.resolve()),
            channel="chrome",
            headless=False,
            args=args,
        )
    except PlaywrightError:
        return playwright.chromium.launch_persistent_context(
            str(user_data_dir.resolve()),
            headless=False,
            args=args,
        )


def resolve_sec_user_id(user_url: str, page: Any) -> str:
    for value in (user_url, page.url):
        sec_user_id = dy.extract_sec_user_id(value)
        if sec_user_id:
            return sec_user_id
    text = page.evaluate(
        """() => {
            const parts = [location.href, document.body ? document.body.innerText : ''];
            for (const script of Array.from(document.scripts)) {
                parts.push(script.textContent || '');
            }
            return parts.join('\\n').slice(0, 200000);
        }"""
    )
    sec_user_id = dy.extract_sec_user_id(text)
    if not sec_user_id:
        raise ExportError("无法从主页链接或页面内容识别 sec_user_id。请使用 https://www.douyin.com/user/MS4wLjAB... 形式的主页链接。")
    return sec_user_id


def harvest_manifest(page: Any, user_url: str, raw_manifest_path: Path, options: ExportOptions) -> list[dict[str, Any]]:
    items = load_existing_manifest(raw_manifest_path)

    print(f"打开主页: {user_url}")
    try:
        page.goto(user_url, wait_until="domcontentloaded", timeout=60000)
    except PlaywrightTimeoutError:
        print("页面加载超时，继续尝试滚动采集。")

    stable_rounds = 0
    last_fingerprint = ""
    started = time.time()

    for _ in range(1, options.max_rounds + 1):
        new_items = page.evaluate(
            """() => {
                const anchors = Array.from(document.querySelectorAll('a[href*="/video/"], a[href*="/note/"]'));
                return anchors.map((anchor) => {
                    const card = anchor.closest('li, [data-e2e], [class*="card"], [class*="item"], div');
                    const title = anchor.getAttribute('title')
                        || anchor.getAttribute('aria-label')
                        || (card && card.innerText)
                        || anchor.innerText
                        || '';
                    return { url: anchor.href, title };
                });
            }"""
        )
        added = merge_items(items, new_items)
        if added:
            save_raw_manifest(raw_manifest_path, user_url, items)
            stable_rounds = 0
        else:
            stable_rounds += 1

        progress_line(len(items), 0, added, stable_rounds, options.stable_rounds)
        if stable_rounds >= options.stable_rounds:
            break

        scroll_page(page, options.scroll_pixels)
        page.wait_for_timeout(options.delay_ms)
        fingerprint = page_scroll_fingerprint(page)
        if fingerprint == last_fingerprint and added == 0:
            stable_rounds += 1
        last_fingerprint = fingerprint

    save_raw_manifest(raw_manifest_path, user_url, items)
    print()
    print(f"采集完成: {len(items)} 个候选作品，用时 {time.time() - started:.1f} 秒")
    print(f"原始清单: {raw_manifest_path.resolve()}")
    return list(items.values())


def author_sec_user_id(item: dict[str, Any]) -> str | None:
    author = item.get("author")
    if not isinstance(author, dict):
        return None
    for key in ("sec_uid", "secUid", "sec_user_id", "secUserId"):
        value = author.get(key)
        if value:
            return str(value)
    return None


def item_title(item: dict[str, Any], fallback: str) -> str:
    for key in ("desc", "title", "caption"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return re.sub(r"\s+", " ", value.strip())[:120]
    return fallback


def is_image_or_note(item: dict[str, Any]) -> bool:
    if item.get("image_post_info") or item.get("images") or item.get("image_infos"):
        return True
    return str(item.get("aweme_type")) in {"68", "150"}


def audit_manifest(
    client: dy.DouyinWebClient,
    raw_items: list[dict[str, Any]],
    source_url: str,
    sec_user_id: str,
    manifest_path: Path,
    rejected_path: Path,
    delay: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    clean: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen: set[str] = set()
    total = len(raw_items)

    print("开始审核 manifest，自动过滤无效作品。")

    def progress(index: int) -> None:
        print(
            f"\r审核进度 {index}/{total}，有效 {len(clean)}，过滤 {len(rejected)}",
            end="",
            flush=True,
        )

    for index, raw in enumerate(raw_items, start=1):
        aweme_id = str(raw.get("aweme_id") or "")
        if not aweme_id:
            aweme_id = dy.extract_aweme_id(str(raw.get("url") or "")) or ""
        if not aweme_id:
            rejected.append({"entry": raw, "reason": "missing_aweme_id"})
            progress(index)
            continue
        if aweme_id in seen:
            rejected.append({"aweme_id": aweme_id, "url": raw.get("url"), "reason": "duplicate"})
            progress(index)
            continue
        seen.add(aweme_id)

        try:
            detail = client.fetch_aweme_detail(aweme_id)
        except Exception as exc:
            rejected.append({"aweme_id": aweme_id, "url": raw.get("url"), "reason": "detail_failed", "message": str(exc)[:300]})
            progress(index)
            continue

        item_author = author_sec_user_id(detail)
        if item_author and item_author != sec_user_id:
            rejected.append({"aweme_id": aweme_id, "url": raw.get("url"), "reason": "author_mismatch", "author_sec_user_id": item_author})
            progress(index)
            continue
        if is_image_or_note(detail):
            rejected.append({"aweme_id": aweme_id, "url": raw.get("url"), "reason": "not_video"})
            progress(index)
            continue
        video_url = item_direct_video_url(detail)
        if not video_url:
            rejected.append({"aweme_id": aweme_id, "url": raw.get("url"), "reason": "missing_video_url"})
            progress(index)
            continue

        clean.append(
            {
                "aweme_id": aweme_id,
                "url": f"https://www.douyin.com/video/{aweme_id}",
                "title": item_title(detail, str(raw.get("title") or aweme_id)),
                "create_time": dy.create_time_or_now(detail),
                "author_sec_user_id": item_author or sec_user_id,
                "video_url": video_url,
            }
        )
        progress(index)
        if delay > 0:
            time.sleep(delay)

    print()
    save_manifest(manifest_path, source_url, sec_user_id, clean)
    save_rejected(rejected_path, source_url, sec_user_id, rejected)
    print(f"审核完成: 有效 {len(clean)}，过滤 {len(rejected)}")
    print(f"有效清单: {manifest_path.resolve()}")
    print(f"过滤记录: {rejected_path.resolve()}")
    return clean, rejected


def save_manifest(path: Path, source_url: str, sec_user_id: str, items: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "source_url": source_url,
        "sec_user_id": sec_user_id,
        "count": len(items),
        "items": items,
    }
    with path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)


def save_rejected(path: Path, source_url: str, sec_user_id: str, items: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "source_url": source_url,
        "sec_user_id": sec_user_id,
        "count": len(items),
        "items": items,
    }
    with path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)


def parse_selection(selection: str) -> list[str]:
    candidate_path = Path(selection)
    try:
        is_file = candidate_path.exists()
    except OSError:
        is_file = False
    if is_file:
        text = candidate_path.read_text(encoding="utf-8")
    else:
        text = selection
    ids: list[str] = []
    seen: set[str] = set()
    for line in re.split(r"[\r\n,，\s]+", text):
        value = line.strip()
        if not value or value.startswith("#"):
            continue
        aweme_id = dy.extract_aweme_id(value)
        if aweme_id and aweme_id not in seen:
            ids.append(aweme_id)
            seen.add(aweme_id)
    if not ids:
        raise ExportError("指定视频里没有识别到任何视频链接或 aweme_id。")
    return ids


def raw_items_from_selection(selected_ids: list[str]) -> list[dict[str, Any]]:
    return [
        {
            "aweme_id": aweme_id,
            "url": f"https://www.douyin.com/video/{aweme_id}",
            "title": "",
        }
        for aweme_id in selected_ids
    ]


def filter_selected(items: list[dict[str, Any]], selected_ids: list[str], rejected: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id = {str(item.get("aweme_id")): item for item in items}
    selected = [by_id[item_id] for item_id in selected_ids if item_id in by_id]
    missing = set(selected_ids) - set(by_id)
    if missing:
        rejected_by_id = {str(item.get("aweme_id")): item.get("reason") for item in rejected if item.get("aweme_id")}
        print("以下指定视频未进入下载队列：")
        for aweme_id in sorted(missing):
            reason = rejected_by_id.get(aweme_id, "not_in_manifest")
            print(f"  {aweme_id}: {reason}")
    return selected


def publish_date(create_time: Any) -> str:
    try:
        timestamp = int(create_time)
    except (TypeError, ValueError):
        return "unknown-date"
    if timestamp > 10_000_000_000:
        timestamp //= 1000
    china_tz = timezone(timedelta(hours=8))
    return datetime.fromtimestamp(timestamp, tz=china_tz).strftime("%Y-%m-%d")


def output_path_for_item(output_dir: Path, item: dict[str, Any]) -> Path:
    aweme_id = str(item.get("aweme_id") or "")
    title = str(item.get("title") or aweme_id)
    stem = safe_filename(f"{publish_date(item.get('create_time'))}_{title}", f"{publish_date(item.get('create_time'))}_{aweme_id}")
    return output_dir / f"{stem}.mp4"


def open_request(request: Request, use_proxy: bool, timeout: int):
    if use_proxy:
        return urlopen(request, timeout=timeout)
    return build_opener(ProxyHandler({})).open(request, timeout=timeout)


def print_download_progress(downloaded: int, total: int | None) -> None:
    if not total:
        print(f"\r    已下载 {downloaded / 1024 / 1024:.1f} MB", end="", flush=True)
        return
    percent = min(downloaded / total * 100, 100)
    bar_width = 24
    filled = int(bar_width * percent / 100)
    bar = "#" * filled + "-" * (bar_width - filled)
    print(
        f"\r    [{bar}] {percent:5.1f}% "
        f"{downloaded / 1024 / 1024:.1f}/{total / 1024 / 1024:.1f} MB",
        end="",
        flush=True,
    )


def download_video(item: dict[str, Any], output_dir: Path, cookies: str, use_proxy: bool) -> Path:
    video_url = str(item.get("video_url") or "")
    if not video_url:
        raise ExportError(f"缺少视频地址: {item.get('aweme_id')}")
    output_path = output_path_for_item(output_dir, item)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists() and output_path.stat().st_size > 0:
        print("    已存在，跳过下载")
        return output_path

    headers = {
        "Accept": "*/*",
        "User-Agent": dy.DEFAULT_USER_AGENT,
        "Referer": "https://www.douyin.com/",
    }
    if cookies:
        headers["Cookie"] = cookies
    request = Request(video_url, headers=headers)

    try:
        with open_request(request, use_proxy, timeout=300) as response:
            content_type = response.headers.get("Content-Type", "")
            if "application/json" in content_type or "text/html" in content_type:
                detail = response.read().decode("utf-8", errors="replace")
                raise ExportError(f"视频下载返回异常内容：{detail[:300]}")
            total_size = int(response.headers.get("Content-Length") or 0) or None
            downloaded = 0
            with output_path.open("wb") as file:
                while True:
                    chunk = response.read(1024 * 512)
                    if not chunk:
                        break
                    file.write(chunk)
                    downloaded += len(chunk)
                    print_download_progress(downloaded, total_size)
            print()
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise ExportError(f"下载失败 HTTP {exc.code}: {detail[:300]}") from exc
    except URLError as exc:
        raise ExportError(f"下载时无法连接：{exc.reason}") from exc
    return output_path


def download_items(items: list[dict[str, Any]], output_dir: Path, cookies: str, options: ExportOptions) -> list[Path]:
    if options.max_items:
        items = items[: options.max_items]
    planned_paths = [output_path_for_item(output_dir, item) for item in items]
    if options.dry_run:
        print(f"[预览] 将下载 {len(items)} 个视频到 {output_dir.resolve()}")
        return planned_paths

    downloaded = 0
    failed = 0
    paths: list[Path] = []
    print(f"开始下载视频，共 {len(items)} 个。")
    for index, item in enumerate(items, start=1):
        print(f"\n[{index}/{len(items)}] 下载: {item.get('title') or item.get('aweme_id')}")
        try:
            path = download_video(item, output_dir, cookies, options.use_proxy)
            print(f"[{index}/{len(items)}] 完成: {path.name}")
            paths.append(path)
            downloaded += 1
        except ExportError as exc:
            failed += 1
            print(f"[{index}/{len(items)}] 失败: {exc}", file=sys.stderr)
        if options.delay > 0:
            time.sleep(options.delay)
    print(f"\n视频处理完成，成功: {downloaded}，失败: {failed}")
    return paths


def extract_audio_files(
    video_dir: Path,
    audio_dir: Path,
    audio_format: str,
    dry_run: bool,
    video_paths: list[Path] | None = None,
) -> None:
    videos = video_paths if video_paths is not None else collect_videos(video_dir)
    if dry_run:
        print(f"[预览] 将从 {len(videos)} 个视频提取音频到 {audio_dir.resolve()}")
        return
    if not videos:
        print("没有找到可提取音频的视频文件。")
        return
    ffmpeg = find_ffmpeg()
    print(f"开始提取音频，共 {len(videos)} 个视频。")
    ok = 0
    failed = 0
    for index, video_path in enumerate(videos, start=1):
        audio_path = (audio_dir / video_path.relative_to(video_dir)).with_suffix(f".{audio_format}")
        print(f"\n[{index}/{len(videos)}] {video_path.name}")
        if extract_one(ffmpeg, video_path, audio_path, audio_format, overwrite=False):
            ok += 1
        else:
            failed += 1
    print(f"\n音频处理完成，成功: {ok}，失败: {failed}")


def confirm(options: ExportOptions, sec_user_id: str, queue_count: int) -> bool:
    if options.yes:
        return True
    print()
    print("即将开始执行：")
    print(f"  用户: {sec_user_id}")
    print(f"  范围: {'全部视频' if options.scope == 'all' else '指定视频'}")
    print(f"  导出: {'只视频' if options.export == 'video' else '视频+音频'}")
    print(f"  下载队列: {queue_count} 个")
    print(f"  视频目录: {(options.download_dir / sec_user_id).resolve()}")
    if options.export == "video-audio":
        print(f"  音频目录: {(options.audio_dir / sec_user_id).resolve()}")
    answer = input("确认开始？输入 y 继续，其它输入取消。\n> ").strip().lower()
    return answer in {"y", "yes"}


def run(options: ExportOptions) -> int:
    with sync_playwright() as playwright:
        context = launch_context(playwright, options.chrome_user_data_dir)
        page = context.pages[0] if context.pages else context.new_page()
        detail_page = context.new_page()
        try:
            try:
                page.goto(options.user_url, wait_until="domcontentloaded", timeout=60000)
            except PlaywrightTimeoutError:
                print("页面加载超时，继续尝试。")
            ensure_login(context, page)

            sec_user_id = resolve_sec_user_id(options.user_url, page)
            video_dir = options.download_dir / sec_user_id
            audio_dir = options.audio_dir / sec_user_id
            client = dy.DouyinWebClient(detail_page)

            if options.scope == "selected":
                selected_ids = parse_selection(options.selection or "")
                raw_manifest_path = video_dir / "manifest.selected.raw.json"
                manifest_path = video_dir / "manifest.selected.json"
                rejected_path = video_dir / "manifest.selected.rejected.json"
                raw_items = raw_items_from_selection(selected_ids)
                save_manifest(raw_manifest_path, options.user_url, sec_user_id, raw_items)
                print(f"指定视频模式: 仅审核 {len(raw_items)} 个指定作品。")
                print(f"指定原始清单: {raw_manifest_path.resolve()}")
            else:
                raw_manifest_path = video_dir / "manifest.raw.json"
                manifest_path = video_dir / "manifest.json"
                rejected_path = video_dir / "manifest.rejected.json"
                raw_items = harvest_manifest(page, options.user_url, raw_manifest_path, options)

            clean, rejected = audit_manifest(
                client,
                raw_items,
                options.user_url,
                sec_user_id,
                manifest_path,
                rejected_path,
                options.delay,
            )

            queue = clean

            if options.max_items:
                queue = queue[: options.max_items]

            if not confirm(options, sec_user_id, len(queue)):
                print("已取消。")
                return 130

            cookies = cookie_header(context.cookies("https://www.douyin.com"))
            downloaded_paths = download_items(queue, video_dir, cookies, options)
            if options.export == "video-audio":
                extract_audio_files(video_dir, audio_dir, options.audio_format, options.dry_run, downloaded_paths)
            return 0
        finally:
            context.close()


def main() -> int:
    try:
        options = build_options(parse_args())
        return run(options)
    except KeyboardInterrupt:
        print("\n已取消。", file=sys.stderr)
        return 130
    except (ExportError, RuntimeError, PlaywrightError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
