"""命令行入口。"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from datetime import datetime, timedelta

from . import __version__
from .balance import fetch_balance
from .logparse import iter_records
from .pricing import BEIJING, Pricing
from .report import aggregate, render_report
from . import statusline as statusline_mod

DEFAULT_ROOT = os.path.expanduser("~/.claude/projects")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dsu",
        description="统计 Claude Code 的 DeepSeek token 用量与费用（本地离线计算）",
    )
    parser.add_argument("-d", "--days", type=int, default=0, help="只统计最近 N 天")
    parser.add_argument("-b", "--balance", action="store_true", help="附带查询账户余额")
    parser.add_argument("-j", "--json", action="store_true", help="以 JSON 输出")
    parser.add_argument("--statusline", action="store_true", help="Claude Code 状态栏模式（从标准输入读取）")
    parser.add_argument("--style", choices=["full", "compact", "minimal"], default="full",
                        help="状态栏样式")
    parser.add_argument("--root", default=DEFAULT_ROOT, help="Claude Code 日志根目录")
    parser.add_argument("--pricing", default=None, help="自定义价目表 JSON 路径")
    parser.add_argument("--version", action="version", version="dsu " + __version__)
    return parser


def _payload_from_stdin() -> dict:
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    pricing = Pricing.load(args.pricing)

    if args.statusline:
        payload = _payload_from_stdin()
        path = statusline_mod.resolve_transcript(payload, args.root)
        statusline_mod.debug_dump(payload, path)
        print(statusline_mod.render(path, pricing, args.root, args.style,
                                    model=payload.get("model"),
                                    session_id=payload.get("session_id") or payload.get("sessionId"),
                                    ctx=payload.get("context_window"),
                                    effort=payload.get("effort")))
        return 0

    stats = {}
    records = list(iter_records(args.root, pricing, stats=stats))
    if args.days:
        cutoff = datetime.now(BEIJING) - timedelta(days=args.days)
        records = [r for r in records if r.ts >= cutoff]

    if args.json:
        totals = aggregate(records, pricing)
        payload = asdict(totals)
        payload["skipped"] = stats.get("skipped", 0)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    balance = None
    failed = False
    if args.balance:
        balance = fetch_balance()
        failed = balance is None

    render_report(records, pricing, days=args.days, balance=balance,
                  balance_failed=failed, stats=stats)
    return 0