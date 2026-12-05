"""Claude Code 状态栏输出。"""
from __future__ import annotations

import os
from datetime import datetime
from typing import List

from .balance import balance_cached
from .logparse import DEFAULT_TAIL_BYTES, iter_records, read_transcript
from .pricing import BEIJING, Pricing
from .report import C, aggregate, fmt_k

SHOW_BALANCE = os.environ.get("DSU_STATUSLINE_BALANCE", "1") != "0"
ICON_IN = os.environ.get("DSU_ICON_IN", "↑")
ICON_OUT = os.environ.get("DSU_ICON_OUT", "↓")


def session_records(path: str, pricing: Pricing):
    if not path or not os.path.exists(path):
        return []
    return list(read_transcript(path, pricing, tail_bytes=DEFAULT_TAIL_BYTES))


def today_records(root: str, pricing: Pricing):
    """今日全部会话的记录，只扫描今天被写过的文件。"""
    today0 = datetime.now(BEIJING).replace(hour=0, minute=0, second=0, microsecond=0)
    return [r for r in iter_records(root, pricing, since=today0) if r.ts >= today0]


def today_cost(root: str, pricing: Pricing) -> float:
    return aggregate(today_records(root, pricing), pricing).cost


def _tokens(inp: int, out: int) -> str:
    return "%s%s %s%s" % (ICON_IN, fmt_k(inp), ICON_OUT, fmt_k(out))


def _money(pricing: Pricing, value: float) -> str:
    return "%s%.4f" % (pricing.currency, value)


def render(path: str, pricing: Pricing, root: str, style: str = "full") -> str:
    session = session_records(path, pricing)
    session_totals = aggregate(session, pricing)

    today = today_records(root, pricing)
    today_totals = aggregate(today, pricing)

    if not session_totals.requests and not today_totals.requests:
        return C("2", "ds") + " 暂无用量"

    if style == "minimal":
        value = today_totals.cost if today_totals.requests else session_totals.cost
        return C("33;1", _money(pricing, value))

    if style == "compact":
        if session_totals.requests:
            parts = [C("36;1", ICON_IN + fmt_k(session_totals.total_input)),
                     C("35;1", ICON_OUT + fmt_k(session_totals.output)),
                     C("33;1", _money(pricing, session_totals.cost))]
        else:
            parts = [C("2", "今日"),
                     C("36;1", ICON_IN + fmt_k(today_totals.total_input)),
                     C("35;1", ICON_OUT + fmt_k(today_totals.output)),
                     C("33;1", _money(pricing, today_totals.cost))]
        if SHOW_BALANCE:
            balance, _ = balance_cached()
            parts += [C("2", "·"),
                      C("32;1", "%.2f" % balance if balance is not None else "—")]
        return " ".join(parts)

    # 上下文占用：优先取本次会话最近一次请求的输入量
    basis = session if session_totals.requests else today
    context = max((r.usage.total_input for r in basis), default=0)
    window = int(os.environ.get("DSU_CONTEXT_WINDOW", "1000000"))
    context_pct = min(context / float(window) * 100, 100) if window else 0
    hit = (session_totals if session_totals.requests else today_totals).hit_rate * 100

    hit_color = "32" if hit >= 60 else ("33" if hit >= 30 else "31")
    ctx_color = "32" if context_pct < 50 else ("33" if context_pct < 80 else "31")
    sep = C("2", "│")

    parts: List[str] = [C("1;36", "DS")]
    if session_totals.requests:
        parts.append(C("2", "本次") + " "
                     + C("1", _tokens(session_totals.total_input, session_totals.output)))
    parts.append(C("2", "今日") + " " + C("1", _tokens(today_totals.total_input, today_totals.output))
                 + " " + C("2", "·") + " " + C("33;1", _money(pricing, today_totals.cost)))
    parts.append(C("2", "缓存") + " " + C(hit_color + ";1", "%.0f%%" % hit)
                 + " " + C("2", "上下文") + " " + C(ctx_color + ";1", "%.0f%%" % context_pct))
    if SHOW_BALANCE:
        balance, stale = balance_cached()
        tone = "2" if balance is None else ("32" if stale else "32;1")
        if balance is not None and balance < 1:
            tone = "31;1"
        parts.append(C("2", "余额") + " " + C(tone, "%.2f" % balance if balance is not None else "—"))
    return (" " + sep + " ").join(parts)