"""价目表与计费规则。

默认内置 DeepSeek 公开价目，可通过 ~/.config/ds-usage/pricing.json 覆盖。
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Sequence, Tuple

BEIJING = timezone(timedelta(hours=8))

# 单价单位：货币 / 每百万 tokens
# 每项为 (空闲时段, 高峰时段)
DEFAULT_MODELS: Dict[str, Dict[str, Tuple[float, float]]] = {
    "deepseek-flash": {"hit": (0.02, 0.04), "miss": (1.0, 2.0), "out": (4.0, 8.0)},
    "deepseek-v4-pro": {"hit": (0.15, 0.30), "miss": (4.5, 9.0), "out": (13.5, 27.0)},
}

# 旧模型名 / 别名 -> 正式模型名
DEFAULT_ALIASES: Dict[str, str] = {
    "deepseek-v4-flash": "deepseek-flash",
    "deepseek-v4-flash-vision-exp": "deepseek-flash",
    "deepseek-chat": "deepseek-flash",
    "deepseek-reasoner": "deepseek-v4-pro",
}

CONFIG_PATH = os.path.expanduser("~/.config/ds-usage/pricing.json")


class Pricing(object):
    """价目表 + 高峰时段判定。"""

    def __init__(
        self,
        models: Optional[Dict[str, Dict[str, Sequence[float]]]] = None,
        aliases: Optional[Dict[str, str]] = None,
        holidays: Optional[Sequence[str]] = None,
        currency: str = "¥",
        peak_days: Sequence[int] = (0, 1, 2, 3, 4),
        peak_windows: Sequence[Sequence[float]] = ((9, 12), (14, 18)),
    ) -> None:
        self.models = {k: {kk: tuple(vv) for kk, vv in v.items()}
                       for k, v in (models or DEFAULT_MODELS).items()}
        self.aliases = dict(aliases if aliases is not None else DEFAULT_ALIASES)
        self.holidays = set(holidays or ())
        self.currency = currency
        self.peak_days = tuple(peak_days)
        self.peak_windows = tuple((float(a), float(b)) for a, b in peak_windows)

    @classmethod
    def load(cls, path: Optional[str] = None) -> "Pricing":
        """读取用户配置，缺失或损坏时退回内置默认值。"""
        path = path or CONFIG_PATH
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return cls()
        if not isinstance(data, dict):
            return cls()
        return cls(
            models=data.get("models"),
            aliases=data.get("aliases"),
            holidays=data.get("holidays"),
            currency=data.get("currency", "¥"),
            peak_days=data.get("peak_days", (0, 1, 2, 3, 4)),
            peak_windows=data.get("peak_windows", ((9, 12), (14, 18))),
        )

    def resolve(self, raw: Optional[str]) -> Optional[str]:
        """把日志里的模型名归一化成价目表里的键。"""
        if not raw:
            return None
        name = str(raw).lower().split("[")[0].strip()
        if not name:
            return None
        if name in self.models:
            return name
        if name in self.aliases:
            return self.aliases[name]
        for key in self.models:
            if name.startswith(key):
                return key
        # 兜底：版本号变体（如 deepseek-flash-1017）
        if "flash" in name and "deepseek-flash" in self.models:
            return "deepseek-flash"
        if "pro" in name and "deepseek-v4-pro" in self.models:
            return "deepseek-v4-pro"
        return None

    def is_peak(self, ts: datetime) -> bool:
        """高峰时段：默认 周一至周五 9:00-12:00、14:00-18:00（北京时间，排除节假日）。"""
        local = ts.astimezone(BEIJING)
        if local.weekday() not in self.peak_days:
            return False
        if local.strftime("%Y-%m-%d") in self.holidays:
            return False
        hour = local.hour + local.minute / 60.0
        return any(start <= hour < end for start, end in self.peak_windows)

    def cost(self, ts: datetime, model: str, usage) -> float:
        """单条请求的费用。usage 需有 input / cache_read / cache_write / output 字段。"""
        price = self.models.get(model)
        if not price:
            return 0.0
        k = 1 if self.is_peak(ts) else 0
        return (
            (usage.input + usage.cache_write) / 1e6 * price["miss"][k]
            + usage.cache_read / 1e6 * price["hit"][k]
            + usage.output / 1e6 * price["out"][k]
        )