# claude-ds-usage

统计 Claude Code 调用 DeepSeek 时的 token 用量与费用，支持在终端状态栏常驻显示。

> 为什么需要它：Claude Code 自带的 `/cost` 只认 Anthropic 的模型名。当你把 `ANTHROPIC_BASE_URL` 指向 DeepSeek 后，模型名是 `deepseek-flash` 这类，Claude Code 认不出来，费用会显示成 0 或按 Anthropic 价格乱算。

```
deepseek-flash[1m] (high) │ 本次 ↑0.07M ↓656 ¥0.03 │ today 0.15M tokens ¥0.08 │ ctx 27% │ 余额 3.78
```

最左边是当前模型，完整显示不做缩写（包括 `[1m]` 这类上下文标记），后面括号是当前思考等级（`effort.level`，老版本没有该字段时取 `CLAUDE_CODE_EFFORT_LEVEL`）。往后四段依次是：**本次**（本会话输入 `↑`、输出 `↓`、花费）、**today**（今日全部会话的 token 总量与花费）、**ctx**（上下文窗口占用）、**余额**。

刚开新会话还没产生用量时，会自动退化成 today 累计，不会显示空白。

## 特性

- **完全本地计算**：解析 Claude Code 自己写的会话日志，不调用任何推理接口，不花 token
- **按官方价目计费**：区分缓存命中 / 未命中、高峰 / 空闲时段
- **状态栏常驻**：当前模型、本次输入输出与花费、今日总量与花费、上下文占用、余额
- **可自定义价目**：换成别家模型或官方调价，改一个 JSON 就行
- **零依赖**：只用 Python 标准库，Python 3.9+

## 安装

### 直接用（不需要安装）

```bash
git clone https://github.com/hzs0623/claude-ds-usage.git
cd claude-ds-usage
./dsu
```

`./dsu` 是个包装脚本，会自己把 `src` 加进模块路径。

### pipx（推荐，装完到处能用）

```bash
pipx install .
```

### pip

```bash
pip install .
```

装完直接运行 `dsu`。

## 用法

```bash
dsu                  # 报表：今天 / 近 7 天 / 近 30 天 / 合计
dsu -d 1             # 只看最近 1 天
dsu -b               # 附带查询账户余额
dsu -j               # JSON 输出，方便接监控脚本
dsu --statusline     # 状态栏模式（Claude Code 会通过 stdin 传入会话信息）
```

## 状态栏配置

编辑 `~/.claude/settings.json`：

```json
{
  "statusLine": {
    "type": "command",
    "command": "dsu --statusline"
  }
}
```

如果用的是 clone 下来的版本，把命令换成包装脚本的绝对路径：

```json
{
  "statusLine": {
    "type": "command",
    "command": "/path/to/claude-ds-usage/dsu --statusline"
  }
}
```

三种样式（`--style`）：

| 样式 | 输出 |
| --- | --- |
| `full`（默认） | `deepseek-flash[1m] (high) │ 本次 ↑0.07M ↓656 ¥0.03 │ today 0.15M tokens ¥0.08 │ ctx 27% │ 余额 3.78` |
| `compact` | `deepseek-flash[1m] ↑68.3k ↓656 ¥0.0183 · 4.91` |
| `minimal` | `¥0.0840` |

颜色：模型名紫、输入青、输出紫、金额黄、余额绿（低于 1 元转红）。`ctx` 按阈值变色：低于 50% 灰、50%~79% 黄、达到 80% 转红提示该 `/compact` 了。百分比优先用 payload 里的 `context_window.used_percentage`（Claude Code 已按实际窗口算好），其次用 `total_input_tokens / context_window_size`，都没有才回退到日志里最近一次请求的输入量。

## 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `DEEPSEEK_API_KEY` | — | 查余额用的 key，也可以用 `ANTHROPIC_AUTH_TOKEN` |
| `DSU_BALANCE_URL` | `https://api.deepseek.com/user/balance` | 余额接口地址 |
| `DSU_BALANCE_TTL` | `60` | 余额缓存秒数，0 表示每次都查 |
| `DSU_STATUSLINE_BALANCE` | `1` | 设为 `0` 关闭状态栏里的余额与今日消费 |
| `DSU_CONTEXT_WINDOW` | `1000000` | 上下文窗口大小，用于算占用百分比 |
| `DSU_ICON_IN` | `↑` | 输入 token 的图标，可换成 `⇡` 或 emoji |
| `DSU_ICON_OUT` | `↓` | 输出 token 的图标 |
| `DSU_COLOR` | `1` | 设为 `0` 关闭颜色 |
| `DSU_SHOW_SESSION` | 关闭 | 设为 `1` 在模型名后显示会话 id 前 4 位，便于区分多个终端 |
| `DSU_STATUSLINE_DEBUG` | 关闭 | 设为 `1` 把每次状态栏收到的 payload 写入 `~/.cache/ds-usage/statusline-debug.jsonl`（保留最近 20 条） |

### 多终端并行

状态栏的「本次」以 stdin payload 里的 `session_id` 为准，去 `~/.claude/projects/*/` 下匹配同名 `.jsonl`。

- 匹配到：只统计这个会话。
- 带 `session_id` 但文件还没落盘（刚开的新会话）：`本次` 整段不显示，只留 today 和余额，避免继承上一个会话的数字。
- payload 完全没有 `session_id` 时，才退回 `transcript_path`。

## 自定义价目

默认价目写死在 `src/ds_usage/pricing.py`，单位是「货币 / 每百万 tokens」，每项为 `(空闲时段, 高峰时段)`。

要覆盖默认值，创建 `~/.config/ds-usage/pricing.json`：

```json
{
  "currency": "$",
  "models": {
    "my-model": {
      "hit":  [0.02, 0.04],
      "miss": [1.0, 2.0],
      "out":  [4.0, 8.0]
    }
  },
  "aliases": {
    "my-model-legacy": "my-model"
  },
  "holidays": ["2026-01-01"],
  "peak_days": [0, 1, 2, 3, 4],
  "peak_windows": [[9, 12], [14, 18]]
}
```

`peak_days` 用 0=周一 到 6=周日。`peak_windows` 是小时区间，左闭右开。判定时区固定为北京时间（DeepSeek 的高峰时段就是这么定义的）。

临时用别的价目表也可以：`dsu --pricing ./my-pricing.json`。完整示例见 `examples/pricing.json`。

## 数据怎么来的

1. 读 `~/.claude/projects/**/*.jsonl`，这是 Claude Code 自己落盘的会话流水
2. 每条 assistant 消息带 `usage`：`input_tokens`、`cache_read_input_tokens`、`cache_creation_input_tokens`、`output_tokens`
3. 累加后乘价目表

几个细节：

- **按 message id 去重**。流式写入会让同一条消息在日志里出现两次，usage 相同，直接相加会翻倍
- **只统计 `deepseek-*` 记录**。日志里如果有别的模型（比如切回 Anthropic 时），会跳过并在报表顶部标出条数
- **状态栏只读会话文件尾部 4MB**，长会话不会越来越卡
- **今日消费只扫今天被写过的文件**，不随历史堆积变慢

## 准确性说明

本地估算和官方余额会有差异，原因：

- 用 curl 直接调接口的请求不进 Claude Code 日志，统计不到
- 节假日高峰判定依赖 `holidays` 配置，没配就会把节假日当高峰算（费用偏高）
- 官方扣费以实际请求为准，可能包含日志未记录的服务端调用

要拿到真实花费，最可靠的办法是定期记录余额快照、用差值反推。

## 开发

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## License

MIT