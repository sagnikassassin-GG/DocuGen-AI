"""Evidence checks shared by the demo and full reader. Keep source offsets intact."""

import re

PRICE = re.compile(
    r"\b(?:fee[s]?|cost[s]?|price|charge[s]?|deposit|rate|fare|how much)\b",
    re.IGNORECASE,
)
MONEY = re.compile(
    r"[$£€₹¥]\s*\d|\b(?:\d+(?:\.\d+)?\s*(?:usd|eur|gbp|inr|dollars?|euros?|pounds?|rupees?)|free|no charge|no fee)\b",
    re.IGNORECASE,
)
TIME = re.compile(
    r"\b(?:[01]?\d|2[0-3]):[0-5]\d\b|\b\d{1,2}\s*(?:am|pm)\b|\b(?:noon|midnight)\b",
    re.IGNORECASE,
)
EXPECTED = (
    (PRICE, MONEY),
    (r"e-?mail", r"[\w.+-]+@[\w.-]+\.\w+"),
    (r"(?:phone|telephone|mobile|fax)(?: number)?", r"\d(?:[(). +\-]*\d){5,}"),
    (
        r"how many|number of",
        r"\d|\b(?:none|zero|one|two|three|four|five|six|seven|eight|nine|ten|dozen|hundred|thousand)\b",
    ),
    (
        r"(?:office|opening|business) hours|what time|opening time|closing time|cutoff",
        TIME,
    ),
)
ATTRIBUTES = (
    r"post(?:al)? code|postcode|zip(?: code)?|pin code",
    r"(?:street |mailing |physical )?address|street|avenue|road|boulevard|lane",
)
REF = re.compile(
    r"\b(?:q(?:uestion)?\s*\.?\s*(?:no\.?\s*)?|^)(\d{1,4})\s*(?:\(([a-z])\))?\s*[?.]?\s*$",
    re.IGNORECASE,
)
TOP = re.compile(
    r"^\s*(?:q(?:uestion)?\s*\.?\s*)?(\d{1,4})(?:[.):]|\s*(?=\())\s*(.*)", re.IGNORECASE
)
PART = re.compile(r"^\s*\(([a-z])\)\s*(.*)", re.IGNORECASE)


def question_span(query, passages):
    """Locate a unique numbered prompt instead of predicting a solution."""
    reference = REF.search(query.strip())
    if not reference:
        return None
    wanted, letter = reference.groups()
    current = None
    found = []
    for row in passages:
        for match in re.finditer(r"[^\n]+", row["body"]):
            line = match.group()
            heading = TOP.match(line)
            if heading:
                current, line = heading.groups()
            if current != wanted:
                continue
            sub = PART.match(line)
            if letter:
                if not sub or sub[1].lower() != letter.lower():
                    continue
                line = sub[2]
            elif not heading:
                continue
            quote = line.strip()
            if quote:
                start = match.end() - len(line.lstrip())
                found.append(
                    {
                        "chunk": str(row["id"]),
                        "quote": quote,
                        "start": start,
                        "score": 1.0,
                    }
                )
    if len(found) == 1:
        return found[0]
    return None


def price_matches_group(question, body, quote):
    """A price for one customer group is not evidence of another group's price."""

    def groups(value):
        labels = re.findall(
            r"\b(?:adult|child(?:ren)?|kid|infant|teen(?:ager)?|student|senior|"
            r"member|visitor|guest|resident|employee|subscriber|non[- ]?member|"
            r"non[- ]?resident|individual|family|families|standard|premium|"
            r"business|economy|regular|vip)s?\b",
            value.casefold(),
        )
        aliases = {
            "children": "child",
            "kid": "child",
            "teenager": "teen",
            "familie": "family",
        }
        normalized = [re.sub(r"[- ]", "", x).removesuffix("s") for x in labels]
        return {aliases.get(x, x) for x in normalized}

    wanted = groups(question)
    if not wanted:
        return True
    clauses = re.split(
        r"[\n;]|(?<=[.!?])\s+|,\s+(?=\D)|\b(?:but|while|whereas)\b",
        body,
        flags=re.IGNORECASE,
    )
    return any(quote in line and wanted <= groups(line) for line in clauses)


def supported(question, body, quote):
    # A question paper lists possibilities. A selected option alone proves nothing.
    if (
        re.search(r"(?im)^\s*(?:q\.?\s*\d+[.)]|(?:\d+[.)]\s*)?\([a-z]\))", body)
        and "?" in body
        and not re.search(
            r"\b(?:time allowed|duration|maximum marks|total marks|subject|class|exam date|school name)\b",
            question,
            re.IGNORECASE,
        )
    ):
        return False
    if PRICE.search(question) and not price_matches_group(question, body, quote):
        return False
    for request, expected in EXPECTED:
        if isinstance(request, str):
            request = re.compile(r"\b(?:" + request + r")\b", re.IGNORECASE)
        if request.search(question):
            match = (
                re.search(expected, quote, re.IGNORECASE)
                if isinstance(expected, str)
                else expected.search(quote)
            )
            if not match:
                return False
    for attribute in ATTRIBUTES:
        pattern = re.compile(r"\b(?:" + attribute + r")\b", re.IGNORECASE)
        if pattern.search(question) and not pattern.search(body):
            return False
    return not (
        re.search(r"\bcolou?r\b", question, re.IGNORECASE)
        and not re.search(
            r"\b(?:colou?r|red|orange|yellow|green|blue|purple|pink|black|white|grey|gray|brown|violet)\b",
            body,
            re.IGNORECASE,
        )
    )
