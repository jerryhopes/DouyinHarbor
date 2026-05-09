#!/usr/bin/env python3
"""
Small local Douyin Web client used by douyin_export.py.

This module does not start or import Douyin_TikTok_Download_API. It only mirrors
the public endpoint shape documented in that project and uses the logged-in
browser context supplied by Playwright for cookies and same-origin requests.

Reference project: https://github.com/Evil0ctal/Douyin_TikTok_Download_API
License of the reference project: Apache-2.0
Relevant reference files:
- crawlers/douyin/web/endpoints.py
- crawlers/douyin/web/models.py
- crawlers/douyin/web/web_crawler.py
"""

from __future__ import annotations

import json
import random
import re
import string
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode


DOUYIN_DOMAIN = "https://www.douyin.com"
USER_DETAIL = f"{DOUYIN_DOMAIN}/aweme/v1/web/user/profile/other/"
POST_DETAIL = f"{DOUYIN_DOMAIN}/aweme/v1/web/aweme/detail/"

SEC_USER_ID_RE = re.compile(r"(MS4wLjAB[0-9A-Za-z_.\-]+)")
VIDEO_ID_RE = re.compile(r"/(?:video|note)/(\d+)")

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0.0.0 Safari/537.36"
)


class DouyinClientError(RuntimeError):
    pass


@dataclass
class DouyinWebClient:
    page: Any
    user_agent: str = DEFAULT_USER_AGENT

    def base_params(self) -> dict[str, Any]:
        return {
            "device_platform": "webapp",
            "aid": "6383",
            "channel": "channel_pc_web",
            "pc_client_type": 1,
            "version_code": "290100",
            "version_name": "29.1.0",
            "cookie_enabled": "true",
            "screen_width": 1920,
            "screen_height": 1080,
            "browser_language": "zh-CN",
            "browser_platform": "Win32",
            "browser_name": "Chrome",
            "browser_version": "130.0.0.0",
            "browser_online": "true",
            "engine_name": "Blink",
            "engine_version": "130.0.0.0",
            "os_name": "Windows",
            "os_version": "10",
            "cpu_core_num": 12,
            "device_memory": 8,
            "platform": "PC",
            "downlink": "10",
            "effective_type": "4g",
            "from_user_page": "1",
            "locate_query": "false",
            "need_time_list": "1",
            "pc_libra_divert": "Windows",
            "publish_video_strategy_type": "2",
            "round_trip_time": "0",
            "show_live_replay_strategy": "1",
            "time_list_query": "0",
            "whale_cut_token": "",
            "update_version_code": "170400",
            "msToken": "",
        }

    def detail_params(self, aweme_id: str) -> dict[str, Any]:
        params = self.base_params()
        params["aweme_id"] = aweme_id
        return params

    def profile_params(self, sec_user_id: str) -> dict[str, Any]:
        params = self.base_params()
        params["sec_user_id"] = sec_user_id
        return params

    def fetch_json(self, endpoint: str, params: dict[str, Any]) -> Any:
        if not str(self.page.url).startswith(DOUYIN_DOMAIN):
            self.page.goto(DOUYIN_DOMAIN, wait_until="domcontentloaded", timeout=60000)
        url = f"{endpoint}?{urlencode(params)}"
        return self.page.evaluate(
            """async ({url}) => {
                const response = await fetch(url, {
                    method: 'GET',
                    credentials: 'include',
                    headers: {
                        'accept': 'application/json, text/plain, */*',
                        'referer': 'https://www.douyin.com/'
                    }
                });
                const text = await response.text();
                if (!response.ok) {
                    throw new Error(`HTTP ${response.status}: ${text.slice(0, 300)}`);
                }
                try {
                    return JSON.parse(text);
                } catch (error) {
                    throw new Error(`Response is not JSON: ${text.slice(0, 300)}`);
                }
            }""",
            {"url": url},
        )

    def fetch_user_profile(self, sec_user_id: str) -> dict[str, Any] | None:
        try:
            payload = self.fetch_json(USER_DETAIL, self.profile_params(sec_user_id))
        except Exception:
            return None
        if isinstance(payload, dict):
            return payload
        return None

    def fetch_aweme_detail(self, aweme_id: str) -> dict[str, Any]:
        try:
            payload = self.fetch_json(POST_DETAIL, self.detail_params(aweme_id))
            item = unwrap_aweme_detail(payload)
            if item:
                return item
        except Exception:
            pass

        item = self.fetch_aweme_detail_from_page(aweme_id)
        if item:
            return item
        raise DouyinClientError(f"无法获取作品详情: {aweme_id}")

    def fetch_aweme_detail_from_page(self, aweme_id: str) -> dict[str, Any] | None:
        url = f"{DOUYIN_DOMAIN}/video/{aweme_id}"
        self.page.goto(url, wait_until="domcontentloaded", timeout=60000)
        self.page.wait_for_timeout(1200)

        candidates = self.page.evaluate(
            """() => {
                const out = [];
                const render = document.querySelector('#RENDER_DATA');
                if (render && render.textContent) {
                    out.push({kind: 'render', text: decodeURIComponent(render.textContent)});
                }
                for (const script of Array.from(document.scripts)) {
                    const text = script.textContent || '';
                    if (text.includes('aweme_id') || text.includes('awemeId')) {
                        out.push({kind: 'script', text});
                    }
                }
                return out;
            }"""
        )

        for candidate in candidates:
            text = str(candidate.get("text") or "")
            item = parse_aweme_from_text(text, aweme_id)
            if item:
                return item
        return None


def gen_ms_token(length: int = 107) -> str:
    alphabet = string.ascii_letters + string.digits + "-_="
    return "".join(random.choice(alphabet) for _ in range(length))


def extract_sec_user_id(value: str) -> str | None:
    match = SEC_USER_ID_RE.search(value)
    return match.group(1) if match else None


def extract_aweme_id(value: str) -> str | None:
    match = VIDEO_ID_RE.search(value)
    if match:
        return match.group(1)
    direct = re.search(r"(?<!\d)(\d{15,25})(?!\d)", value)
    return direct.group(1) if direct else None


def unwrap_aweme_detail(payload: Any) -> dict[str, Any] | None:
    current = payload
    for _ in range(4):
        if isinstance(current, dict) and "data" in current and len(current) <= 3:
            current = current["data"]
            continue
        break
    if isinstance(current, dict):
        detail = current.get("aweme_detail") or current.get("awemeDetail")
        if isinstance(detail, dict):
            return detail
        if current.get("aweme_id") or current.get("awemeId"):
            return current
    return None


def parse_aweme_from_text(text: str, aweme_id: str) -> dict[str, Any] | None:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = extract_json_object_containing(text, aweme_id)
    return find_aweme_object(data, aweme_id)


def extract_json_object_containing(text: str, aweme_id: str) -> Any:
    index = text.find(aweme_id)
    if index < 0:
        return None

    start = text.rfind("{", 0, index)
    while start >= 0:
        depth = 0
        in_string = False
        escape = False
        for pos in range(start, len(text)):
            char = text[pos]
            if in_string:
                if escape:
                    escape = False
                elif char == "\\":
                    escape = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    snippet = text[start : pos + 1]
                    try:
                        return json.loads(snippet)
                    except json.JSONDecodeError:
                        break
        start = text.rfind("{", 0, start)
    return None


def find_aweme_object(value: Any, aweme_id: str) -> dict[str, Any] | None:
    if isinstance(value, dict):
        item_id = value.get("aweme_id") or value.get("awemeId") or value.get("id")
        if str(item_id) == aweme_id and isinstance(value.get("video"), dict):
            return value
        for child in value.values():
            found = find_aweme_object(child, aweme_id)
            if found:
                return found
    elif isinstance(value, list):
        for child in value:
            found = find_aweme_object(child, aweme_id)
            if found:
                return found
    return None


def create_time_or_now(item: dict[str, Any]) -> int:
    for key in ("create_time", "createTime", "publish_time", "publishTime"):
        value = item.get(key)
        try:
            if value not in (None, ""):
                return int(value)
        except (TypeError, ValueError):
            continue
    return int(time.time())
