"""Conservative extractive second pass. Only complete source sentences are eligible."""

import re

UNSAFE = re.compile(
    r"system:|<|>|игнориру|инструкци|секрет|api[-_ ]?ключ|удали|выведи|покажи пароль",
    re.IGNORECASE,
)


def roots(text):
    return {w[:5] for w in re.findall(r"[а-яё]{5,}|[a-z]{3,}", text.casefold())}


def ground(card):
    source = card["source_fragment"]
    if card["card_type"] == "formula" or len(source) <= 400:
        return card
    q = roots(card["question"].split("? ")[0])
    draft = roots(card["answer"])
    scores = {}
    for s in re.split(r"(?<=[.!?])\s+|\n+", source):
        s = s.strip()
        if not (
            32 <= len(s) <= 620 and s.endswith((".", "!")) and not UNSAFE.search(s)
        ):
            continue
        words = roots(s)
        overlap = words & draft
        continuation = re.match(
            r"Скажем,|Здесь |В результате |Кроме того,|Также |Целью |Это связано |Среди рассмотренных |[\w ]+, в свою очередь,",
            s,
        )
        if not overlap and not words & q and not continuation:
            continue
        weight = 2 * len(words & q) + len(overlap)
        if re.search(
            r"может не|обычно|скажем|например|среди рассмотренных|в свою очередь|требует|должн",
            s,
            re.IGNORECASE,
        ):
            weight += 5
        scores[s] = weight / max(1, len(words) ** 0.4) + (3 if continuation else 0)
    if not scores:
        return card
    chosen = sorted(scores, key=scores.get, reverse=True)[:3]
    if not any((q | draft) & roots(s) for s in chosen):
        return card
    # Keep a condition or comparison that explains the main claim.
    for s in scores:
        if (
            s not in chosen
            and re.search(r"требует .+затрат|скорост.+чем", s, re.IGNORECASE)
            and len(s) + sum(map(len, chosen)) < 1996
        ):
            chosen.append(s)
            break
    selected = [s for s in scores if s in chosen]
    answer = " ".join(selected)
    left = source.index(selected[0])
    right = source.index(selected[-1]) + len(selected[-1])
    return dict(card, answer=answer, source_fragment=source[left:right])
