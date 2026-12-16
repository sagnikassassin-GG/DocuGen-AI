"""Document operations with reproducible source labels."""

import ast
import html
import io
import re
import unicodedata
from collections import Counter
from decimal import Decimal, DecimalException, localcontext

import pymupdf
from documents import prepare, units
from docx import Document


def load(name, data):
    originals = []
    chunks = prepare(name, data, originals=originals, max_bytes=8 * 1048576)
    rows = originals + [
        (p["location"], p["body"]) for p in chunks if p["location"].startswith("Table ")
    ]
    if not rows:
        rows = [(p["location"], p["body"]) for p in chunks]
    return {"name": name, "rows": rows, "chunks": chunks}


def number(cell):
    s = re.sub(r"[$€£₹,\s]", "", str(cell))
    if re.fullmatch(r"\(\d+(?:\.\d+)?\)", s):
        s = "-" + s[1:-1]
    if len(s) > 32 or not re.fullmatch(r"-?\d+(?:\.\d+)?", s):
        raise ValueError("Choose numeric cells with consistent units.")
    return Decimal(s)


def growth(old, new):
    if old <= 0 or new < 0:
        raise ValueError("Growth requires a positive baseline and nonnegative revenue.")
    return (new - old) * 100 / old


def annual(doc):
    """Require a labeled total and an unambiguous annual year pair on the same page."""
    hits = {}
    rows = doc["rows"]
    if rows and rows[0][0].startswith(("Line ", "Paragraph ")):
        rows = [(f"{rows[0][0]} – {rows[-1][0]}", "\n".join(s for _, s in rows))]
    for label, body in rows:
        lines = body.splitlines()
        for i, line in enumerate(lines):
            match = re.fullmatch(
                r"\s*(?:total\s+)?(?:net sales|revenues?)\s*(?:\(\d\))?\s*:?\s*([\d,.$€£₹\s]+)",
                line,
                re.I,
            )
            if not match:
                continue
            vals = re.findall(r"[\d,]+(?:\.\d+)?", match[1])
            if len(vals) not in (2, 4):
                continue
            for j in range(i - 1, max(-1, i - 12), -1):
                years = re.findall(r"\b(?:19|20)\d{2}\b", lines[j])
                if len(years) != len(vals):
                    continue
                before = " ".join(lines[max(0, j - 4) : j + 1]).lower()
                periods = re.findall(
                    r"\b(?:three months|quarter|twelve months|years?|annual|fiscal year)\s*(?:ended|ending)?\b",
                    before,
                )
                if not periods or not periods[-1].startswith(
                    ("twelve", "year", "annual", "fiscal")
                ):
                    break
                if len(vals) == 4 and (years[:2] != years[2:] or len(periods) < 2):
                    break
                pairs = sorted(zip(map(int, years[-2:]), map(number, vals[-2:])))
                (y0, v0), (y1, v1) = pairs
                if y1 - y0 != 1:
                    break
                key = (y0, y1, v0, v1)
                hits.setdefault(key, (label, "\n".join(lines[max(0, j - 2) : i + 1])))
                break
    if len(hits) != 1:
        raise ValueError(
            "Annual revenue columns missing or ambiguous. Select the statement page or use the table tool."
        )
    (y0, y1, v0, v1), (label, proof) = next(iter(hits.items()))
    rate = growth(v0, v1)
    return (y0, y1), rate, f"{doc['name']} · {label}", proof, v0, v1


def compare(docs):
    results = [annual(d) for d in docs]
    if len({r[0] for r in results}) != 1:
        raise ValueError("The fiscal year pairs differ. Choose matching years.")
    results.sort(key=lambda r: r[1], reverse=True)
    parts = []
    for (y0, y1), rate, source, proof, before, after in results:
        detail = f"Revenue changed by {after - before:+,} in the report's units."
        # Only attribute movements if the component rows reconcile in both years.
        lines = proof.splitlines()
        for j, line in enumerate(lines):
            years = re.findall(r"\b20\d{2}\b", line)
            if len(years) not in (2, 4):
                continue
            components = {}
            for row in lines[j + 1 : -1]:
                match = re.fullmatch(r"\s*([^\d$]+?)\s+([$,\d.\s]+)", row)
                if not match:
                    continue
                nums = re.findall(r"[\d,]+(?:\.\d+)?", match[2])
                if len(nums) != len(years):
                    continue
                pairs = dict(zip(map(int, years[-2:]), map(number, nums[-2:])))
                if set(pairs) == {y0, y1}:
                    components[match[1].strip()] = (pairs[y0], pairs[y1])
            if len(components) > 1 and tuple(map(sum, zip(*components.values()))) == (
                before,
                after,
            ):
                detail += (
                    " Components: "
                    + ", ".join(f"{k} {b - a:+,}" for k, (a, b) in components.items())
                    + "."
                )
        parts.append(
            (
                f"FY{y0} to FY{y1} growth {rate:.2f}%\n"
                f"({after:,} − {before:,}) ÷ {before:,} × 100\n" + detail,
                source,
                proof,
            )
        )
    if len(results) >= 2:
        gap = results[0][1] - results[-1][1]
        parts.append(
            (
                f"Growth spread {gap:.2f} percentage points. "
                + (
                    "Each percentage measures the change against that company's own prior-year revenue. "
                    "Fiscal closing dates can differ. These totals alone do not establish business causes."
                ),
                "Calculation from the figures above",
                "",
            )
        )
    return parts, {r[2]: float(round(r[1], 2)) for r in results}


def grid(name, data, page, layout):
    if len(data) > 8 * 1048576:
        raise ValueError("Select a smaller document.")
    if name.lower().endswith(".csv"):
        rows = [row for _, row in units(name, data)]
        return [list(rows[0])] + [list(r.values()) for r in rows]
    if name.lower().endswith(".docx"):
        next(units(name, data), None)
        table = Document(io.BytesIO(data)).tables[page - 1]
        return [[c.text.strip() for c in r.cells] for r in table.rows]
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if len(doc) > 50 or doc.needs_pass or page > len(doc):
            raise ValueError(
                "Select a valid page in an unlocked PDF of up to 50 pages."
            )
        p = doc[page - 1]
        if layout == "Aligned text":
            rows = []
            for line in p.get_text(sort=True).splitlines():
                row = re.split(
                    r"\s{2,}|\s+(?=\$)", re.sub(r"\$\s+(?=\d)", "$", line.strip())
                )
                if len(row) > 1:
                    rows.append(row)
            return rows
        return [
            row
            for table in p.find_tables(strategy=layout).tables
            for row in table.extract()
        ]


def calc(expr):
    if len(expr) > 160 or not re.fullmatch(r"[0-9.+*/()\s-]+", expr):
        raise ValueError("Enter numbers and arithmetic operators only.")

    def visit(n):
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return Decimal(ast.get_source_segment(expr, n))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.UAdd, ast.USub)):
            return visit(n.operand) * (-1 if isinstance(n.op, ast.USub) else 1)
        if isinstance(n, ast.BinOp):
            a, b = visit(n.left), visit(n.right)
            if isinstance(n.op, ast.Add):
                return a + b
            if isinstance(n.op, ast.Sub):
                return a - b
            if isinstance(n.op, ast.Mult):
                return a * b
            if isinstance(n.op, ast.Div):
                return a / b
            if isinstance(n.op, ast.Pow) and b == int(b) and abs(b) <= 12:
                return a ** int(b)
        raise ValueError("Use +, -, *, /, parentheses or a small integer power (**).")

    with localcontext() as ctx:
        ctx.prec = 32
        ctx.Emax = 120
        ctx.Emin = -120
        try:
            return str(visit(ast.parse(expr, mode="eval").body))
        except (SyntaxError, DecimalException, OverflowError):
            raise ValueError(
                "Check the expression, divisor and size of the result."
            ) from None


def tokens(s):
    # Preserve combining marks used in Bengali and Devanagari.
    s = unicodedata.normalize("NFC", s.casefold())
    return set(
        "".join(
            c if c.isalnum() or unicodedata.category(c).startswith("M") else " "
            for c in s
        ).split()
    ) - {
        "what",
        "a",
        "the",
        "is",
        "and",
        "of",
        "in",
        "for",
        "how",
        "are",
        "it",
        "this",
        "to",
        "was",
        "which",
        "did",
        "who",
        "কী",
        "কি",
        "है",
        "क्या",
    }


def refs_for(docs, query, overview=False, budget=26000):
    refs = {}
    for doc in docs:
        candidates = []
        for loc, body in doc["rows"]:
            for start in range(0, len(body), 950):
                candidates.append(
                    (doc["name"] + " · " + loc, body[start : start + 950])
                )
        if not candidates:
            continue
        if overview:
            n = min(len(candidates), max(1, budget // len(docs) // 950))
            candidates = [
                candidates[round(i * (len(candidates) - 1) / max(1, n - 1))]
                for i in range(n)
            ]
        else:
            words = tokens(query)
            candidates.sort(key=lambda r: len(words & tokens(r[1])), reverse=True)
        left = budget // len(docs)
        for label, body in candidates[:80]:
            if left < 80:
                break
            refs[f"S{len(refs) + 1}"] = (label, body[:left])
            left -= len(body) + 50
    return refs


def highlights(docs, query="", limit=6):
    out = []
    for doc in docs:
        sentences = []
        for loc, body in doc["rows"]:
            for line in re.split(r"(?<=[.!?।])\s+|\n+", body):
                if len(line.strip()) >= 5:
                    sentences.append((loc, line.strip(), tokens(line)))
        freq = Counter(w for _, _, words in sentences for w in words)
        q = tokens(query)

        def score(row):
            words = row[2]
            return (
                len(q & words)
                if query
                else sum(freq[w] for w in words) / max(1, len(words)) ** 0.5
            )

        if query:
            chosen = [
                r for r in sorted(sentences, key=score, reverse=True) if score(r)
            ][:limit]
        else:
            count = min(limit, len(sentences))
            chosen = [
                max(
                    sentences[
                        i * len(sentences) // count : (i + 1) * len(sentences) // count
                    ],
                    key=score,
                )
                for i in range(count)
            ]
        out.extend((line, doc["name"] + " · " + loc, "") for loc, line, _ in chosen)
    return out


def export(items, title, word):
    lines = [title]
    for text, source, quote in items:
        lines += [source, text]
        if quote:
            lines.append("Source excerpt\n" + quote)
    lines = [re.sub(r"[\x00-\x08\x0b-\x1f]", "", s) for s in lines]
    stream = io.BytesIO()
    if word:
        doc = Document()
        doc.add_heading(lines[0], 0)
        for s in lines[1:]:
            doc.add_paragraph(s)
        doc.save(stream)
    else:
        content = "".join(
            "<p>" + html.escape(s).replace("\n", "<br>") + "</p>" for s in lines
        )
        story = pymupdf.Story(
            html=content,
            user_css="body{font:11pt sans-serif;color:#142e40}p{overflow-wrap:break-word}",
        )
        writer = pymupdf.DocumentWriter(stream)
        page = pymupdf.paper_rect("a4")
        for _ in range(160):
            dev = writer.begin_page(page)
            more, _ = story.place(page + (42, 42, -42, -42))
            story.draw(dev)
            writer.end_page()
            if not more:
                break
        writer.close()
        if more:
            raise ValueError("Shorten the selection before exporting.")
    return stream.getvalue()
