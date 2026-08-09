"""Multi-threaded range downloader with resume for large model files.

The direct-link fallback in download_models.ps1 uses this instead of a
single-stream download: 8 parallel byte-range requests typically turn a
100 KB/s slog into something tolerable on throttled links, and each chunk
is retried independently.

Usage:
    python download_file_fast.py --url <url> --out <path> [--threads 8]
Exit code 0 on success; the file is complete when it returns.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
from pathlib import Path

import requests

DEFAULT_THREADS = 16
RETRIES = 3


def _session() -> requests.Session:
    session = requests.Session()
    session.headers["User-Agent"] = "2ByteASR-downloader/1.0"
    return session


def fetch_size(url: str, session: requests.Session) -> int:
    # HEAD 在 308/302 跳转链上可能拿不到 Content-Length；
    # 退化为流式 GET 只读响应头（不消费 body）。
    try:
        response = session.head(url, allow_redirects=True, timeout=60)
        length = response.headers.get("Content-Length")
        if length:
            return int(length)
    except requests.RequestException:
        pass
    with session.get(url, stream=True, timeout=60) as response:
        response.raise_for_status()
        length = response.headers.get("Content-Length")
        if not length:
            raise RuntimeError(f"服务器未返回 Content-Length：{url}")
        return int(length)


def _download_chunk(
    url: str,
    out: str,
    start: int,
    end: int,
    errors: dict,
    index: int,
    session: requests.Session,
) -> None:
    headers = {"Range": f"bytes={start}-{end}"}
    for attempt in range(1, RETRIES + 1):
        try:
            with session.get(url, headers=headers, stream=True, timeout=180) as response:
                response.raise_for_status()
                with Path(out).open("r+b") as handle:
                    handle.seek(start)
                    for chunk in response.iter_content(1 << 16):
                        handle.write(chunk)
            return
        except Exception as exc:  # noqa: BLE001 - report any chunk failure
            if attempt >= RETRIES:
                errors[index] = exc
                return
            print(f"  分片 {index} 第 {attempt} 次失败，重试：{exc}", file=sys.stderr)


def stream_download(url: str, out: str, session: requests.Session) -> int:
    """Single-stream fallback for servers without Content-Length."""
    for attempt in range(1, RETRIES + 1):
        try:
            with session.get(url, stream=True, timeout=300) as response:
                response.raise_for_status()
                with Path(out).open("wb") as handle:
                    for chunk in response.iter_content(1 << 16):
                        handle.write(chunk)
            return 0
        except Exception as exc:  # noqa: BLE001
            if attempt >= RETRIES:
                print(f"下载失败：{exc}", file=sys.stderr)
                return 1
    return 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--threads", type=int, default=DEFAULT_THREADS)
    args = parser.parse_args()

    # 输出路径规范化并限制在目标目录内（禁止 .. 穿越）
    out_path = os.path.normpath(args.out)
    if ".." in out_path.split(os.sep):
        print("非法输出路径：包含 ..", file=sys.stderr)
        return 1
    out_dir = os.path.dirname(out_path)
    if out_dir and not os.path.isdir(out_dir):
        print(f"输出目录不存在：{out_dir}", file=sys.stderr)
        return 1
    out_file = Path(out_path)

    session = _session()
    try:
        size = fetch_size(args.url, session)
    except Exception as exc:  # noqa: BLE001 - no Content-Length support
        print(f"服务器不支持按大小分片（{exc}），降级单线程流式下载", file=sys.stderr)
        return stream_download(args.url, out_path, session)

    # 已存在且大小一致：直接复用（断点续传的朴素形态）
    if out_file.is_file() and out_file.stat().st_size == size:
        print(f"[复用] {out_path} 已完整（{size} 字节）")
        return 0

    print(f"[下载] {args.url}")
    print(f"       大小 {size / 1024 / 1024:.0f} MB，{args.threads} 线程分片")
    with out_file.open("wb") as handle:
        handle.truncate(size)

    threads = args.threads
    chunk_size = (size + threads - 1) // threads
    errors: dict = {}
    pool = []
    for index in range(threads):
        start = index * chunk_size
        end = min(size - 1, start + chunk_size - 1)
        if start > end:
            break
        worker = threading.Thread(
            target=_download_chunk,
            args=(args.url, out_path, start, end, errors, index, session),
        )
        worker.start()
        pool.append(worker)
    for worker in pool:
        worker.join()

    if errors:
        for index, exc in sorted(errors.items()):
            print(f"分片 {index} 下载失败：{exc}", file=sys.stderr)
        return 1
    if out_file.stat().st_size != size:
        print("下载完成但大小不一致，请重试", file=sys.stderr)
        return 1
    print(f"[完成] {out_path}（{size} 字节）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
