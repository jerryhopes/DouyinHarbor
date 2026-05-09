#!/usr/bin/env python3
"""
Extract audio from downloaded videos.

The script uses ffmpeg if it is on PATH, otherwise it tries the local
imageio-ffmpeg package installed under .vendor.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path


VENDOR_DIR = Path(__file__).resolve().parent / ".vendor"
if VENDOR_DIR.exists():
    sys.path.insert(0, str(VENDOR_DIR))


def find_ffmpeg() -> str:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        return ffmpeg

    try:
        import imageio_ffmpeg
    except ImportError as exc:
        raise RuntimeError(
            "未找到 ffmpeg，也未找到 imageio-ffmpeg。请先运行：\n"
            "python -m pip install --target .\\.vendor imageio-ffmpeg"
        ) from exc

    return imageio_ffmpeg.get_ffmpeg_exe()


def target_path(video_path: Path, input_dir: Path, output_dir: Path, audio_format: str) -> Path:
    relative = video_path.relative_to(input_dir)
    return (output_dir / relative).with_suffix(f".{audio_format}")


def collect_videos(input_dir: Path) -> list[Path]:
    videos = []
    for suffix in ("*.mp4", "*.mov", "*.mkv", "*.webm"):
        videos.extend(input_dir.rglob(suffix))
    return sorted(videos)


def extract_one(ffmpeg: str, video_path: Path, audio_path: Path, audio_format: str, overwrite: bool) -> bool:
    if audio_path.exists() and audio_path.stat().st_size > 0 and not overwrite:
        print(f"已存在，跳过: {audio_path.name}")
        return True

    audio_path.parent.mkdir(parents=True, exist_ok=True)
    if audio_format == "m4a":
        codec_args = ["-vn", "-c:a", "copy"]
    elif audio_format == "mp3":
        codec_args = ["-vn", "-c:a", "libmp3lame", "-q:a", "2"]
    else:
        codec_args = ["-vn", "-c:a", "copy"]

    command = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y" if overwrite else "-n",
        "-i",
        str(video_path),
        *codec_args,
        str(audio_path),
    ]

    result = subprocess.run(command, text=True, capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        if audio_path.exists() and audio_path.stat().st_size == 0:
            audio_path.unlink()
        print(f"失败: {video_path.name}")
        message = (result.stderr or result.stdout).strip()
        if message:
            print(f"  {message[:500]}")
        return False

    print(f"完成: {audio_path.name}")
    return True


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="批量从视频中提取音频。")
    parser.add_argument("input_dir", help="视频目录")
    parser.add_argument("-o", "--output-dir", default="audio", help="音频输出目录，默认 audio")
    parser.add_argument("--format", choices=("m4a", "mp3"), default="m4a", help="输出格式，默认 m4a")
    parser.add_argument("--overwrite", action="store_true", help="覆盖已存在音频")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    input_dir = Path(args.input_dir).resolve()
    output_dir = Path(args.output_dir).resolve()

    if not input_dir.exists():
        print(f"视频目录不存在: {input_dir}", file=sys.stderr)
        return 1

    try:
        ffmpeg = find_ffmpeg()
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    videos = collect_videos(input_dir)
    if not videos:
        print(f"没有找到视频文件: {input_dir}")
        return 0

    print(f"ffmpeg: {ffmpeg}")
    print(f"视频目录: {input_dir}")
    print(f"输出目录: {output_dir}")
    print(f"视频数量: {len(videos)}")

    ok = 0
    failed = 0
    for index, video_path in enumerate(videos, start=1):
        audio_path = target_path(video_path, input_dir, output_dir, args.format)
        print(f"\n[{index}/{len(videos)}] {video_path.name}")
        if extract_one(ffmpeg, video_path, audio_path, args.format, args.overwrite):
            ok += 1
        else:
            failed += 1

    print(f"\n处理完成，成功: {ok}，失败: {failed}")
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
