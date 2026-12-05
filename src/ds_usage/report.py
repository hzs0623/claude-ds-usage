"""用量汇总与终端报表。"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .pricing import BEIJING, Pricing

SPARK = "▁▂▃▄▅▆▇█"
COLOR_ON = os.environ.get("DSU_COLOR", "1") != "0"


def C(code: str, text: str) -> str:
    """终端着色；环境变量 DSU_COLOR=0 可关闭。"""
    return "\x1b[%sm%s\x1b[0m" % (code, text) if COLOR_ON else str(text)


def width(text: str) -> int:
    """按东亚字符宽度计算显示宽度。"""
    total = 0
    for ch in str(text):
        total += 2 if ord(ch) > 0x2E80 else 1
    return total


def pad(text: str, size: int, align: str = "left") -> str:
    text = str(text)
    gap = max(0, size - width(text))
    return (" " * gap + text) if align == "right" else (text + " " * gap)


def fmt_m(n: int) -> str:
    """状态栏用：统一以 M 为单位，万以下才写原值。"""
    n = int(n or 0)
    if n >= 10_000:
        return "%.2fM" % (n / 1_000_000.0)
    if n >= 1000:
        return "%.3fM" % (n / 1_000_000.0)
    return str(n)


def fmt_k(n: int) -> str:
    if n >= 1_000_000:
        return "%.2fM" % (n / 1_000_000.0)
    if n >= 1000:
        return "%.1fk" % (n / 1000.0)
    return str(n)


def bar(ratio: float, size: int = 18) -> str:
    filled = int(round(ratio * size))
    return "█" * filled + "░" * (size - filled)


def spark(values: Sequence[float]) -> str:
    top = max(values) if values else 0
    if top <= 0:
        return SPARK[0] * len(values)
    return "".join(SPARK[min(int(v / top * 7 + 0.5), 7)] for v in values)


@dataclass
class Totals:
    requests: int = 0
    input: int = 0
    cache_read: int = 0
    cache_write: int = 0
    output: int = 0
    cost: float = 0.0
    peak_cost: float = 0.0
    offpeak_cost: float = 0.0
    by_model: Dict[str, Dict] = field(default_factory=dict)

    @property
    def total_input(self) -> int:
        return self.input + self.cache_read + self.cache_write

    @property
    def hit_rate(self) -> float:
        return self.cache_read / self.total_input if self.total_input else 0.0


def aggregate(records: Iterable, pricing: Pricing) -> Totals:
    totals = Totals()
    for record in records:
        cost = pricing.cost(record.ts, record.model, record.usage)
        totals.requests += 1
        totals.input += record.usage.input
        totals.cache_read += record.usage.cache_read
        totals.cache_write += record.usage.cache_write
        totals.output += record.usage.output
        totals.cost += cost
        if pricing.is_peak(record.ts):
            totals.peak_cost += cost
        else:
            totals.offpeak_cost += cost
        bucket = totals.by_model.setdefault(
            record.model, {"requests": 0, "tokens": 0, "cost": 0.0})
        bucket["requests"] += 1
        bucket["tokens"] += record.usage.total_input + record.usage.output
        bucket["cost"] += cost
    return totals


def daily_series(records: Iterable, pricing: Pricing, days: int = 7) -> List[Tuple[str, float]]:
    today = datetime.now(BEIJING).replace(hour=0, minute=0, second=0, microsecond=0)
    bucket: Dict[str, float] = {}
    for record in records:
        key = record.ts.strftime("%Y-%m-%d")
        bucket[key] = bucket.get(key, 0.0) + pricing.cost(record.ts, record.model, record.usage)
    result = []
    for offset in range(days - 1, -1, -1):
        day = today - timedelta(days=offset)
        result.append((day.strftime("%m-%d"), bucket.get(day.strftime("%Y-%m-%d"), 0.0)))
    return result


def render_report(
    records: List,
    pricing: Pricing,
    days: int = 0,
    balance: Optional[float] = None,
    balance_failed: bool = False,
    stats: Optional[Dict] = None,
) -> None:
    now = datetime.now(BEIJING)
    today0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tty = sys.stdout.isatty() and COLOR_ON
    cur = pricing.currency

    def D(code: str, text: str) -> str:
        return C(code, text) if tty else str(text)

    total = aggregate(records, pricing)
    today = aggregate([r for r in records if r.ts >= today0], pricing)
    week = aggregate([r for r in records if r.ts >= now - timedelta(days=7)], pricing)
    month = aggregate([r for r in records if r.ts >= now - timedelta(days=30)], pricing)

    print()
    print("  " + D("1", "DeepSeek 用量 · Claude Code")
          + D("2", "（近 %d 天）" % days if days else "（全部）"))
    source = "本地会话日志 · 计入 %d 条请求" % total.requests
    if stats and stats.get("skipped"):
        source += " · 跳过 %d 条（非 deepseek 模型）" % stats["skipped"]
    if stats and stats.get("no_ts"):
        source += " · %d 条无时间戳" % stats["no_ts"]
    print("  " + D("2", source))
    print("  " + D("2", "─" * 62))

    head = ["区间", "请求", "输入", "缓存命中", "输出", "费用(%s)" % cur]
    widths = [10, 7, 10, 10, 10, 10]
    print("  " + "".join(pad(h, w, "left" if i == 0 else "right")
                         for i, (h, w) in enumerate(zip(head, widths))))
    rows = [("今天", today), ("近 7 天", week), ("近 30 天", month), ("合计", total)]
    for label, item in rows:
        cells = [
            label, str(item.requests), fmt_k(item.input),
            fmt_k(item.cache_read), fmt_k(item.output), "%.4f" % item.cost,
        ]
        cells = [pad(v, w, "right" if i else "left") for i, (v, w) in enumerate(zip(cells, widths))]
        if tty:
            cells[-1] = C("33;1", cells[-1])
            if label == "合计":
                cells = [C("1", c) for c in cells]
        print("  " + "".join(cells))

    if total.requests:
        print("  " + D("2", "─" * 62))
        color = "32" if total.hit_rate >= 0.6 else ("33" if total.hit_rate >= 0.3 else "31")
        print("  " + pad("缓存命中率", 12) + D(color + ";1", "%.1f%%" % (total.hit_rate * 100))
              + "  " + D(color, bar(total.hit_rate)))
        print("  " + pad("费用构成", 12) + D("2", "高峰") + " "
              + D("33", "%s%.4f" % (cur, total.peak_cost))
              + D("2", "  ·  空闲 ") + D("33", "%s%.4f" % (cur, total.offpeak_cost)))
        print("  " + pad("平均单次", 12) + D("33", "%s%.4f" % (cur, total.cost / total.requests))
              + D("2", "  ·  总 tokens ") + D("1", fmt_k(total.total_input + total.output)))
        series = daily_series(records, pricing, 7)
        if any(v for _, v in series):
            peak = max(series, key=lambda x: x[1])
            print("  " + pad("近 7 天", 12) + D("36;1", spark([v for _, v in series]))
                  + D("2", "  峰值 %s%.4f（%s）" % (cur, peak[1], peak[0])))
        if total.by_model:
            print()
            for name, item in sorted(total.by_model.items(), key=lambda x: -x[1]["cost"]):
                print("  " + D("36;1", pad(name, 18))
                      + pad(str(item["requests"]) + " 次", 9, "right")
                      + "  " + pad(fmt_k(item["tokens"]), 9, "right") + " tokens  "
                      + D("33", "%s%.4f" % (cur, item["cost"])))
    else:
        print("  暂无用量记录")

    if balance is not None or balance_failed:
        print()
        if balance is None:
            print("  账户余额：查询失败（检查 API key 或网络）")
        else:
            print("  账户余额：%s%.2f" % (cur, balance))
    print()