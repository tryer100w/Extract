"""LLM 文本响应解析工具.

提供从 LLM 原始输出中提取并解析 JSON 的统一能力，支持常见的容错场景：
  - 去除 Markdown 代码块包裹（```json ... ```）
  - 去除首尾的解释性文字，定位首个完整 JSON 对象
  - 容忍 Python 风格注释 // 与 /* */
  - 自动修复 JSON 末尾多余逗号
  - 解析失败时抛出 LLMJSONParseError

设计上仅负责"尽力解析"，不负责业务级重试或回退。
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Optional


class LLMJSONParseError(ValueError):
    """LLM 响应内容无法解析为 JSON."""


# ```json ... ``` 或 ``` ... ``` 包裹
_CODE_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(\{.*?\}|\[.*?\])\s*```", re.DOTALL)
# 单行 // 注释（允许行首有空白和标点，例如 ", // 注释"）
_LINE_COMMENT_RE = re.compile(r"[ \t]*//[^\n]*", re.MULTILINE)
# 块注释 /* ... */
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)


def _strip_code_fence(text: str) -> str:
    """剥离 Markdown 代码块包裹；找不到则原样返回."""
    m = _CODE_FENCE_RE.search(text)
    return m.group(1) if m else text


def _strip_comments(text: str) -> str:
    """移除 // 和 /* */ 注释（LLM 偶尔会输出带注释的 JSON）."""
    text = _BLOCK_COMMENT_RE.sub("", text)
    text = _LINE_COMMENT_RE.sub("", text)
    return text


def _fix_trailing_commas(text: str) -> str:
    """修复 JSON 中对象/数组末尾的多余逗号: ,} -> }, ,] -> ]."""
    return re.sub(r",\s*([}\]])", r"\1", text)


def _slice_first_json(text: str) -> str:
    """定位首个完整 JSON 对象/数组的子串.

    策略:
      1. 找到第一个 { 或 [
      2. 从该位置起反向匹配配对括号,返回能完整闭合的最长前缀
      3. 兜底:取首 { 到末 } 之间
    """
    starts = [i for i, ch in enumerate(text) if ch in "{["]
    if not starts:
        raise LLMJSONParseError("LLM 响应中未找到 JSON 起止符 '{' 或 '['")

    open_ch, close_ch = ("{", "}") if text[starts[0]] == "{" else ("[", "]")
    depth = 0
    in_str = False
    escape = False
    for i in range(starts[0], len(text)):
        ch = text[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return text[starts[0]:i + 1]

    # 兜底:找首 { 到末 }
    last = text.rfind(close_ch)
    if last > starts[0]:
        return text[starts[0]:last + 1]
    raise LLMJSONParseError("LLM 响应中 JSON 括号未闭合")


def parse_llm_json(content: str) -> Dict[str, Any]:
    """从 LLM 原始响应中尽力解析 JSON 对象.

    Args:
        content: LLM 返回的原始字符串.

    Returns:
        解析得到的字典.

    Raises:
        LLMJSONParseError: 当无法从 content 中解析出合法 JSON 对象时.
    """
    if not content or not content.strip():
        raise LLMJSONParseError("LLM 响应为空")

    # 1) 剥离代码块
    text = _strip_code_fence(content)
    # 2) 定位首个 JSON 子串
    candidate = _slice_first_json(text)
    # 3) 移除注释
    candidate = _strip_comments(candidate)
    # 4) 直接解析
    try:
        result = json.loads(candidate)
    except json.JSONDecodeError:
        # 5) 修复末尾逗号后再试一次
        repaired = _fix_trailing_commas(candidate)
        try:
            result = json.loads(repaired)
        except json.JSONDecodeError as exc:
            raise LLMJSONParseError(
                f"LLM 响应 JSON 解析失败: {exc}; 内容片段={candidate[:200]!r}"
            ) from exc

    if not isinstance(result, dict):
        raise LLMJSONParseError(
            f"LLM 响应顶层必须是 JSON 对象，实际为 {type(result).__name__}"
        )
    return result


def try_parse_llm_json(content: str) -> Optional[Dict[str, Any]]:
    """便捷包装:解析失败时返回 None 而非抛异常.

    适合"先快速试一次，失败就走别的分支"的场景.
    """
    try:
        return parse_llm_json(content)
    except LLMJSONParseError:
        return None