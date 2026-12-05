"""解析 Claude Code 的会话日志（~/.claude/projects/**/*.jsonl）。"""
from __future__ import annotations

import glob
import json
import os
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, Iterator, Optional, Set

from .pricing import BEIJING, Pricing

DEFAULT_TAIL_BYTES = 4 * 1024 * 1024


@dataclass
class Usage:
    input: int = 0
    cache_read: int = 0
    cache_write: int = 0
    output: int = 0

    @property
    def total_input(self) -> int:
        return self.input + self.cache_read + self.cache_write


@dataclass
class Record:
    ts: datetime
    model: str
    usage: Usage
    msg_id: Optional[str] = None


def parse_ts(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(BEIJING)
    except ValueError:
        return None


def _usage_of(msg: Dict) -> Optional[Usage]:
    raw = msg.get("usage")
    if not isinstance(raw, dict):
        return None
    return Usage(
        int(raw.get("input_tokens") or 0),
        int(raw.get("cache_read_input_tokens") or 0),
        int(raw.get("cache_creation_input_tokens") or 0),
        int(raw.get("output_tokens") or 0),
    )


def iter_lines(path: str, tail_bytes: int = 0) -> Iterator[str]:
    """逐行读取；文件超过 tail_bytes 时只读尾部，避免长会话拖慢状态栏。"""
    try:
        size = os.path.getsize(path)
        fh = open(path, "r", encoding="utf-8", errors="ignore")
    except OSError:
        return
    with fh:
        if tail_bytes and size > tail_bytes:
            fh.seek(size - tail_bytes)
            fh.readline()
        for line in fh:
            yield line


def read_transcript(
    path: str,
    pricing: Pricing,
    seen: Optional[Set[str]] = None,
    tail_bytes: int = 0,
    stats: Optional[Dict] = None,
) -> Iterator[Record]:
    """读取单个会话文件。同一 message id 只计一次（流式写入会重复落盘）。"""
    if seen is None:
        seen = set()
    for line in iter_lines(path, tail_bytes):
        line = line.strip()
        if not line or '"usage"' not in line:
            continue
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        msg = data.get("message") or {}
        usage = _usage_of(msg)
        if usage is None:
            continue
        raw_model = msg.get("model")
        model = pricing.resolve(raw_model)
        if not model:
            if stats is not None:
                stats["skipped"] = stats.get("skipped", 0) + 1
                if raw_model:
                    stats.setdefault("models", set()).add(str(raw_model))
            continue
        ts = parse_ts(data.get("timestamp"))
        if ts is None:
            if stats is not None:
                stats["no_ts"] = stats.get("no_ts", 0) + 1
            continue
        msg_id = msg.get("id") or data.get("uuid")
        if msg_id:
            if msg_id in seen:
                continue
            seen.add(msg_id)
        yield Record(ts, model, usage, msg_id)


def iter_records(
    root: str,
    pricing: Pricing,
    since: Optional[datetime] = None,
    stats: Optional[Dict] = None,
    seen: Optional[Set[str]] = None,
) -> Iterator[Record]:
    """遍历所有会话文件。since 给定时只扫描在该时间之后被写过的文件。"""
    if seen is None:
        seen = set()
    paths = glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True)
    if since is not None:
        cutoff = since.timestamp()
        paths = [p for p in paths if _mtime(p) >= cutoff]
    for path in paths:
        for record in read_transcript(path, pricing, seen=seen, stats=stats):
            yield record


def _mtime(path: str) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0