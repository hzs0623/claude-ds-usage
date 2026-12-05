"""账户余额查询与本地缓存。"""
from __future__ import annotations

import json
import os
import time
from typing import Optional, Tuple

BALANCE_URL = os.environ.get("DSU_BALANCE_URL", "https://api.deepseek.com/user/balance")
CACHE_PATH = os.path.expanduser("~/.cache/ds-usage/balance.json")


def api_key() -> Optional[str]:
    for name in ("DEEPSEEK_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"):
        value = os.environ.get(name)
        if value:
            return value
    return None


def fetch_balance(timeout: float = 4.0) -> Optional[float]:
    """查询余额（该接口免费，不消耗 token）。失败返回 None。"""
    key = api_key()
    if not key:
        return None
    import urllib.request  # 懒加载：仅查余额时才引入 ssl/http

    request = urllib.request.Request(BALANCE_URL, headers={"Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception:
        return None
    infos = data.get("balance_infos") or []
    for info in infos:
        if info.get("currency") == "CNY":
            try:
                return float(info.get("total_balance") or 0)
            except (TypeError, ValueError):
                return None
    if infos:
        try:
            return float(infos[0].get("total_balance") or 0)
        except (TypeError, ValueError):
            return None
    return None


def _read_cache() -> Optional[dict]:
    try:
        with open(CACHE_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_cache(balance: float) -> None:
    try:
        os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
        with open(CACHE_PATH, "w", encoding="utf-8") as fh:
            json.dump({"ts": time.time(), "balance": balance}, fh)
    except OSError:
        pass


def balance_cached() -> Tuple[Optional[float], bool]:
    """带缓存的余额，返回 (余额, 是否用的是过期缓存)。"""
    ttl = float(os.environ.get("DSU_BALANCE_TTL", "60"))
    cached = _read_cache()
    now = time.time()
    if cached and now - float(cached.get("ts", 0)) < ttl:
        return cached.get("balance"), False
    balance = fetch_balance()
    if balance is None:
        if cached:
            return cached.get("balance"), True
        return None, True
    _write_cache(balance)
    return balance, False