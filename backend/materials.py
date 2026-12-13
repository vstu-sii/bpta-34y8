import io
import re
import unicodedata

from fastapi import HTTPException
from pypdf import PdfReader


def require(ok, msg="Действие недоступно. Обновите страницу.", code=409):
    if not ok:
        raise HTTPException(code, msg)


def normalize(s):
    return " ".join(unicodedata.normalize("NFKC", s).casefold().split())


def parse(name, data, qname, qdata):
    require(
        0 < len(data) <= 10485760 and 0 < len(qdata) <= 65536,
        "Нужны два непустых файла до 10 МиБ и 64 КиБ.",
        422,
    )
    pdf = name.lower().endswith(".pdf")
    require(
        (pdf or name.lower().endswith((".txt", ".md")))
        and qname.lower().endswith(".txt"),
        "Нужен TXT, MD или PDF и вопросы TXT.",
        422,
    )
    try:
        qs = [
            s.strip()
            for s in qdata.decode("utf-8-sig").replace("\0", "").splitlines()
            if s.strip()
        ]
        if pdf:
            reader = PdfReader(io.BytesIO(data))
            require(len(reader.pages) <= 100, "PDF больше 100 страниц.", 422)
            blocks = [p.extract_text() for p in reader.pages]
        else:
            blocks = re.split(
                r"\n[ \t]*\n",
                data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n"),
            )
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 - malformed PDFs can raise arbitrary parser errors
        raise HTTPException(422, "Проверьте кодировку UTF-8 или целостность PDF.")
    require(
        1 <= len(qs) <= 100
        and max(map(len, qs)) <= 500
        and len(set(map(normalize, qs))) == len(qs),
        "Укажите 1–100 разных вопросов до 500 символов.",
        422,
    )
    chunks = []
    source = ""
    for i, block in enumerate(blocks, 1):
        block = block.replace("\0", "").strip()
        if not block:
            continue
        if source:
            source += "\n\n"
        part = 0
        while block:
            part += 1
            n = 5000
            if len(block) > n:
                n = max(block.rfind(" ", 0, n), block.rfind("\n", 0, n)) + 1 or n
            text, block = block[:n], block[n:]
            start = len(source)
            source += text
            if text.strip():
                chunks.append(
                    (
                        len(chunks) + 1,
                        f"{'page' if pdf else 'block'}:{i}/part:{part}",
                        i if pdf else None,
                        start,
                        len(source),
                        text,
                    )
                )
            require(
                len(source) <= 200000 and len(chunks) <= 100,
                "Максимум 200000 символов и 100 фрагментов.",
                422,
            )
    require(chunks, "Нет текста. Для скана нужен OCR.", 422)
    return source, qs, chunks
