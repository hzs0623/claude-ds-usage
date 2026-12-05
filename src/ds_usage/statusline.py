"""Claude Code 状态栏输出。"""
from __future__ import annotations

import os
from datetime import datetime
from typing import List, Optional

from .balance import balance_cached
from .logparse import DEFAULT_TAIL_BYTES, iter_records, read_transcript
from .pricing import BEIJING, Pricing
from .report import C, aggregate, fmt_k

SHOW_BALANCE = os.environ.get("DSU_STATUSLINE_BALANCE", "1") != "0"


def session_records(path: str, pricing: Pricing):
    if not path or not os.path.exists(path):
        return []
    return list(read_transcript(path, pricing, tail_bytes=DEFAULT_TAIL_BYTES))


def today_cost(root: str, pricing: Pricing) -> float:
    """今日累计花费，只扫描今天被写过的会话文件。"""
    today0 = datetime.now(BEIJING).replace(hour=0, minute=0, second=0, microsecond=0)
    records = [r for r in iter_records(root, pricing, since=today0) if r.ts >= today0]
    return aggregate(records, pricing).cost


def render(path: str, pricing: Pricing, root: str, style: str = "full") -> str:
    records = session_records(path, pricing)
    totals = aggregate(records, pricing)
    if not totals.requests:
        return C("2", "ds") + " 无用量"

    total_in = totals.total_input
    hit = totals.hit_rate * 100
    context = max((r.usage.total_input for r in records), default=0)
    window = int(os.environ.get("DSU_CONTEXT_WINDOW", "1000000"))
    context_pct = min(context / float(window) * 100, 100) if window else 0
    cur = pricing.currency

    if style == "minimal":
        return C("33;1", "%s%.4f" % (cur, totals.cost))

    if style == "compact":
        parts = [
            C("36;1", "↑" + fmt_k(total_in)),
            C("2", "·"),
            C("35;1", "↓" + fmt_k(totals.output)),
            C("2", "·"),
            C("33;1", "%s%.4f" % (cur, totals.cost)),
        ]
        if SHOW_BALANCE:
            balance, _ = balance_cached()
            parts += [
                C("2", "·"),
                C("32;1", "%.2f" % balance if balance is not None else "—"),
                C("2", "·"),
                C("33;1", "%.4f" % today_cost(root, pricing)),
            ]
        return " ".join(parts)

    hit_color = "32" if hit >= 60 else ("33" if hit >= 30 else "31")
    ctx_color = "32" if context_pct < 50 else ("33" if context_pct < 80 else "31")
    sep = C("2", "│")
    parts: List[str] = [
        C("1;36", "DS"),
        C("2", "入 ") + C("1", fmt_k(total_in)) + "  " + C("2", "出 ") + C("1", fmt_k(totals.output)),
        C("2", "缓存 ") + C(hit_color + ";1", "%.0f%%" % hit)
        + "  " + C("2", "上下文 ") + C(ctx_color + ";1", "%.0f%%" % context_pct),
    ]
    if SHOW_BALANCE:
        balance, stale = balance_cached()
        tone = "2" if balance is None else ("32" if stale else "32;1")
        if balance is not None and balance < 1:
            tone = "31;1"
        label = "%.2f" % balance if balance is not None else "—"
        parts.append(C("2", "余额 ") + C(tone, label))
        parts.append(C("2", "今日 ") + C("33;1", "%.4f" % today_cost(root, pricing)))
    parts.append(C("33;1", "%s%.4f" % (cur, totals.cost)))
    return (" " + sep + " ").join(parts)