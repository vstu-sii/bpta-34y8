"""Read-only evidence tool. No dynamic execution or external resources."""

import asyncio
import re

from ml.models.runtime import Invalid


class FormulaTimeout(Invalid):
    """No card is safe to persist if the calculation did not finish."""


def formulas(text):
    return re.findall(r"\b\w+ +[=≈] +[\w */(),+]+(?=[.;\n]|$)", text)


def calculate(text, question, tool):
    if tool not in formulas(text):
        raise Invalid("unknown formula")
    symbols = set(re.findall(r"[A-Za-z_]\w*", tool)) - {"max"}
    variables = [
        f"{symbol} — {desc.strip()}"
        for symbol, desc in re.findall(r"(\w+) — ([^;.,\n]+)", text)
        if symbol in symbols
    ]
    if not variables:
        raise Invalid("no definitions")
    answer = tool + ". " + "; ".join(variables) + "."

    def number(pattern):
        found = re.findall(pattern, question, re.IGNORECASE)
        if len(found) != 1 or len(found[0]) > 9 or int(found[0]) <= 0:
            raise Invalid("ambiguous quantity")
        return int(found[0])

    if (
        tool
        == "t_comp = (N_elements * N_operations_per_element) / (f_clock * throughput_process)"
    ):
        answer += " Число операций делим на операции в секунду, получаем секунды."
        if re.search("вычисл|рассчита", question, re.IGNORECASE):
            n = number(r"(?<![\d.,-])(\d+) элемент")
            ops = number(r"(?<![\d.,-])(\d+) операц\w* (?:на элемент|при)")
            freq = number(r"(?<![\d.,-])(\d+) МГц")
            rate = number(r"(?<![\d.,-])(\d+) операц\w* (?:за|на) такт")
            answer += f" По данным вопроса {n} × {ops} / ({freq} × 10⁶ × {rate}) с = {n * ops / (freq * rate):g} мкс."
    elif (
        tool == "t_RC_SB = N_iterations * (t_comm + t_comp)" and "без наложения" in text
    ):
        answer += " Одиночная буферизация без наложения обмена и вычислений."
    elif (
        tool == "t_RC_DB ≈ N_iterations * max(t_comm, t_comp)" and "перекрытием" in text
    ):
        answer += " При двойной буферизации обмен и вычисления перекрываются. Темп задаёт более долгая стадия. Это приближение."
        if "итераци" in question:
            n = number(r"(?<![\d.,-])(\d+) итераци")
            a = number(r"t_comm *= *(\d+) мс")
            b = number(r"t_comp *= *(\d+) мс")
            answer += f" По данным вопроса DB ≈ {n * max(a, b)} мс."
            if "t_RC_SB = N_iterations * (t_comm + t_comp)" in text:
                answer += f" Без перекрытия SB = {n * (a + b)} мс. Отношение SB/DB ≈ {(a + b) / max(a, b):g}."
    return answer, variables


async def invoke(scope, chunk, question, tool, timeout=0.25):
    if scope != "read:formula" or not isinstance(tool, str) or len(tool) > 500:
        raise Invalid("tool denied")
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(calculate, chunk["text"], question, tool), timeout
        )
    except TimeoutError as exc:
        raise FormulaTimeout("formula timeout") from exc
