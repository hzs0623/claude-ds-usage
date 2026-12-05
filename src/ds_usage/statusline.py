"""Claude Code 状态栏输出。"""
from __future__ import annotations

import glob
import json
import os
import time
from datetime import datetime
from typing import List

from .balance import balance_cached
from .logparse import DEFAULT_TAIL_BYTES, iter_records, read_transcript
from .pricing import BEIJING, Pricing
from .report import C, aggregate, fmt_m

SHOW_BALANCE = os.environ.get("DSU_STATUSLINE_BALANCE", "1") != "0"
ICON_IN = os.environ.get("DSU_ICON_IN", "↑")
ICON_OUT = os.environ.get("DSU_ICON_OUT", "↓")
SHOW_SESSION = os.environ.get("DSU_SHOW_SESSION", "") not in ("", "0")
DEBUG = os.environ.get("DSU_STATUSLINE_DEBUG", "") not in ("", "0")
DEBUG_PATH = os.path.expanduser("~/.cache/ds-usage/statusline-debug.jsonl")


def resolve_transcript(payload: dict, root: str) -> str:
    """定位当前会话文件。

    session_id 是权威来源：命中同名 .jsonl 就用它；带了 session_id 但文件还不存在
    （刚开的新会话），就返回空，绝不退回 transcript_path —— 那时它往往还指向
    上一个会话，会让新会话显示旧数据。
    只有 payload 完全没给 session_id 时，才退回 transcript_path。
    """
    session_id = payload.get("session_id") or payload.get("sessionId")
    if session_id:
        matches = glob.glob(os.path.join(root, "*", str(session_id) + ".jsonl"))
        if matches:
            return max(matches, key=os.path.getmtime)
        return ""
    return (payload.get("transcript_path") or payload.get("transcriptPath") or "")


def debug_dump(payload: dict, path: str) -> None:
    if not DEBUG:
        return
    try:
        os.makedirs(os.path.dirname(DEBUG_PATH), exist_ok=True)
        with open(DEBUG_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": time.time(), "resolved": path, "payload": payload},
                                ensure_ascii=False) + "\n")
        # 只保留最后 20 条
        with open(DEBUG_PATH, "r", encoding="utf-8") as fh:
            lines = fh.readlines()[-20:]
        with open(DEBUG_PATH, "w", encoding="utf-8") as fh:
            fh.writelines(lines)
    except OSError:
        pass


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


def context_percent(ctx, session, has_session: bool) -> float:
    """上下文占用百分比。

    优先用 payload 里的 context_window（Claude Code 自己算好的，含缓存读写），
    拿不到才回退到会话日志里最近一次请求的输入量。
    """
    if isinstance(ctx, dict) and ctx.get("used_percentage") is not None:
        return min(float(ctx["used_percentage"]), 100.0)

    used = size = 0
    # payload 带了 context_window 就以它为准（新会话这里就是 0），没有才回退到日志
    from_payload = isinstance(ctx, dict) and ctx.get("total_input_tokens") is not None
    if from_payload:
        used = ctx.get("total_input_tokens") or 0
        size = ctx.get("context_window_size") or 0
    else:
        basis = session if has_session else []
        used = max((r.usage.total_input for r in basis), default=0)
    window = int(size or os.environ.get("DSU_CONTEXT_WINDOW", "1000000"))
    if not window:
        return 0.0
    return min(used / float(window) * 100, 100)


def _ctx_tone(pct: float) -> str:
    if pct >= 80:
        return "31;1"
    if pct >= 50:
        return "33"
    return "37"


def _sum_tokens(totals) -> str:
    """今日总 token 量：输入（命中 + 未命中）加输出。"""
    return C("36;1", fmt_m(totals.total_input + totals.output)) + " " + C("2", "tokens")


def _money(pricing: Pricing, value: float) -> str:
    return "%s%.2f" % (pricing.currency, value)


def _effort_label(payload_effort, model) -> str:
    """思考等级：优先 payload 的 effort.level，其次环境变量。"""
    level = None
    if isinstance(payload_effort, dict):
        level = payload_effort.get("level")
    elif isinstance(payload_effort, str):
        level = payload_effort
    if not level and isinstance(model, dict):
        level = model.get("effort") or model.get("effort_level")
    level = level or os.environ.get("CLAUDE_CODE_EFFORT_LEVEL") or ""
    return "(" + str(level).strip() + ")" if str(level).strip() else ""


def _model_label(raw) -> str:
    """取展示用的模型名，原样显示，不做任何缩写。"""
    if isinstance(raw, dict):
        raw = raw.get("display_name") or raw.get("id") or ""
    name = str(raw or "").strip()
    return name or "ds"


def render(path: str, pricing: Pricing, root: str, style: str = "full", model=None,
           session_id=None, ctx=None, effort=None) -> str:
    session = session_records(path, pricing)
    session_totals = aggregate(session, pricing)

    today = today_records(root, pricing)
    today_totals = aggregate(today, pricing)

    if not session_totals.requests and not today_totals.requests:
        return C("2", _model_label(model)) + " 暂无用量"

    if style == "minimal":
        value = today_totals.cost if today_totals.requests else session_totals.cost
        return C("33;1", _money(pricing, value))

    name = _model_label(model or (session[-1].model if session else ""))
    effort_text = _effort_label(effort, model)
    tag = C("2", "·" + str(session_id)[:4]) if (SHOW_SESSION and session_id) else ""
    head = C("35;1", name) + (C("2", " " + effort_text) if effort_text else "") + tag

    if style == "compact":
        if session_totals.requests:
            parts = [head,
                     C("36;1", ICON_IN + fmt_m(session_totals.total_input)),
                     C("35;1", ICON_OUT + fmt_m(session_totals.output)),
                     C("33;1", _money(pricing, session_totals.cost))]
        else:
            parts = [head,
                     C("2", "today"),
                     _sum_tokens(today_totals),
                     C("33;1", _money(pricing, today_totals.cost))]
        if SHOW_BALANCE:
            balance, _ = balance_cached()
            parts += [C("2", "·"),
                      C("32;1", "%.2f" % balance if balance is not None else "—")]
        return " ".join(parts)

    sep = C("2", "│")
    parts: List[str] = [head]

    if session_totals.requests:
        parts.append(C("2", "本次") + " "
                     + C("36;1", ICON_IN + fmt_m(session_totals.total_input)) + " "
                     + C("35;1", ICON_OUT + fmt_m(session_totals.output)) + " "
                     + C("33;1", _money(pricing, session_totals.cost)))
    else:
        parts.append(C("2", "本次") + " " + C("2", "—"))

    parts.append(C("2", "today") + " " + _sum_tokens(today_totals) + " "
                 + C("33;1", _money(pricing, today_totals.cost)))

    pct = context_percent(ctx, session, bool(session_totals.requests))
    parts.append(C("2", "ctx") + " " + C(_ctx_tone(pct), "%.0f%%" % pct))
    if SHOW_BALANCE:
        balance, stale = balance_cached()
        tone = "2" if balance is None else ("32" if stale else "32;1")
        if balance is not None and balance < 1:
            tone = "31;1"
        parts.append(C("2", "余额") + " " + C(tone, "%.2f" % balance if balance is not None else "—"))
    return (" " + sep + " ").join(parts)