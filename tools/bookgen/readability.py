"""A small local readability estimate used by the wizard's level step.

This is not a CEFR certification: it looks at sentence length, word length and
long-word density, then maps the score to A1–C2. The WebUI can also ask the
configured model for a second opinion; the local number stays as the fallback.
"""

from __future__ import annotations

import re

from .paths import split_sentences, word_count

LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")


def measure(text: str) -> dict:
    words = WORD.findall(text)
    sentences = split_sentences(text)
    if not words:
        raise ValueError("正文为空，无法评估等级")
    sentence_count = max(1, len(sentences))
    long_words = sum(1 for word in words if len(word) >= 8)
    return {
        "words": len(words),
        "sentences": sentence_count,
        "avgSentence": round(len(words) / sentence_count, 1),
        "avgWord": round(sum(len(word) for word in words) / len(words), 2),
        "longRatio": round(long_words / len(words), 3),
    }


def recommend(text: str) -> dict:
    stats = measure(text)
    score = (
        (stats["avgSentence"] - 12) / 5
        + (stats["avgWord"] - 4.0) * 3
        + (stats["longRatio"] - 0.06) * 15
    )
    thresholds = (0.5, 1.5, 2.8, 4.2, 5.8)
    index = 0
    while index < len(thresholds) and score >= thresholds[index]:
        index += 1
    level = LEVELS[index]
    reason = (
        f"平均句长 {stats['avgSentence']} 词、平均词长 {stats['avgWord']}、"
        f"8 字母以上词占 {round(stats['longRatio'] * 100)}%；"
        f"共 {stats['words']} 词。"
    )
    return {"level": level, "reason": reason, "stats": stats, "source": "local"}


def prompt_for(text: str, limit_words: int = 1200) -> str:
    excerpt = " ".join(text.split()[:limit_words])
    return f"""你是英语分级阅读编辑。根据下面的英文原文片段，判断它适合的 CEFR 等级。
只输出 JSON：{{"level":"A1|A2|B1|B2|C1|C2","reason":"一句中文理由"}}。
判断依据：句子平均长度、从句密度、词汇难度、习语与抽象程度。不要评价内容，不要输出其他字段。

原文片段：
{excerpt}
"""
