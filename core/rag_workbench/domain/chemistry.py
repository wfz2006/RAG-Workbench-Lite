"""Small, dependency-free chemical formula helpers shared by retrieval and data layers."""

import math
import re
import unicodedata

ELEMENTS = {
    "H",
    "He",
    "Li",
    "Be",
    "B",
    "C",
    "N",
    "O",
    "F",
    "Ne",
    "Na",
    "Mg",
    "Al",
    "Si",
    "P",
    "S",
    "Cl",
    "Ar",
    "K",
    "Ca",
    "Sc",
    "Ti",
    "V",
    "Cr",
    "Mn",
    "Fe",
    "Co",
    "Ni",
    "Cu",
    "Zn",
    "Ga",
    "Ge",
    "As",
    "Se",
    "Br",
    "Kr",
    "Rb",
    "Sr",
    "Y",
    "Zr",
    "Nb",
    "Mo",
    "Tc",
    "Ru",
    "Rh",
    "Pd",
    "Ag",
    "Cd",
    "In",
    "Sn",
    "Sb",
    "Te",
    "I",
    "Xe",
    "Cs",
    "Ba",
    "La",
    "Ce",
    "Pr",
    "Nd",
    "Pm",
    "Sm",
    "Eu",
    "Gd",
    "Tb",
    "Dy",
    "Ho",
    "Er",
    "Tm",
    "Yb",
    "Lu",
    "Hf",
    "Ta",
    "W",
    "Re",
    "Os",
    "Ir",
    "Pt",
    "Au",
    "Hg",
    "Tl",
    "Pb",
    "Bi",
    "Po",
    "At",
    "Rn",
    "Fr",
    "Ra",
    "Ac",
    "Th",
    "Pa",
    "U",
    "Np",
    "Pu",
    "Am",
    "Cm",
    "Bk",
    "Cf",
    "Es",
    "Fm",
    "Md",
    "No",
    "Lr",
    "Rf",
    "Db",
    "Sg",
    "Bh",
    "Hs",
    "Mt",
    "Ds",
    "Rg",
    "Cn",
    "Nh",
    "Fl",
    "Mc",
    "Lv",
    "Ts",
    "Og",
}
FORMULA_TOKEN = re.compile(r"([A-Z][a-z]?)(\d*\.?\d*)?")
ELEMENT_TOKEN = re.compile(r"(?<![A-Za-z])([A-Z][a-z]?)(?![a-z])")
FORMULA_CANDIDATE = re.compile(r"(?<![A-Za-z0-9])((?:[A-Z][a-z]?\d*(?:\.\d+)?){2,})(?![A-Za-z0-9])")
# Short acronyms and non-chemical identifiers that happen to tokenize as element symbols.
FORMULA_ACRONYMS = {
    "FIB", "CIP", "HIP", "SPS", "ECAP", "HEA", "UTS", "XRD", "SEM", "TEM",
    "EDS", "EBSD", "BSE", "DSC", "TGA", "BET", "XPS", "UPS", "AFM", "STM",
    "SAD", "OM", "CHK", "CPU", "GPU", "TPU", "VIP", "FPS", "PIN", "WIN",
    "COS", "PBS", "CNS", "IPS", "VPS", "POS", "NOS", "ICS", "CBS", "NPS",
    "WBS", "BIS", "CIS", "HIS", "BIN", "SIN", "FIN", "KIN", "CON", "SON",
    "NON", "PUN", "FUN", "SUN", "BIC", "B2B", "B2C", "P2P", "K8S", "C2C",
    "H2H", "W3C", "API", "RAG", "LLM", "SQL", "PDF", "CSV", "XML", "URL",
    "CEO", "CFO", "KPI", "ROI", "SLA", "MVP", "COT", "MOE", "SFT", "PPO",
    "DPO", "NLP", "CNN", "RNN", "GNN", "MLP", "SSD", "HDD", "RAM", "ROM",
    "SSH", "TLS", "SSL", "DNS", "HTTP", "JSON", "HTML", "YAML", "UTF",
    "UUID", "CUDA", "ONNX", "FAISS", "BM25",
}
_EXPLICIT_UPPER_FORMULAS = {"KOH", "HCN", "HNO", "SCN", "NOH"}


def parse_formula(value: str) -> tuple[str, list[str]] | None:
    """Return a reduced formula and its elements for a compact chemical formula."""
    text = unicodedata.normalize("NFKC", value or "").strip().replace(" ", "")
    if not text or len(text) > 60 or not re.fullmatch(r"[A-Za-z0-9.]+", text):
        return None
    parts: list[tuple[str, float]] = []
    position = 0
    for match in FORMULA_TOKEN.finditer(text):
        if match.start() != position:
            return None
        symbol = match.group(1)
        if symbol not in ELEMENTS:
            return None
        raw = match.group(2) or "1"
        try:
            amount = float(raw)
        except ValueError:
            return None
        if not math.isfinite(amount) or amount <= 0:
            return None
        parts.append((symbol, amount))
        position = match.end()
    if position != len(text) or not parts:
        return None
    if len(parts) < 2 and not any(match.group(2) for match in FORMULA_TOKEN.finditer(text)):
        return None
    scale = 1
    while any(abs(amount * scale - round(amount * scale)) > 1e-6 for _, amount in parts):
        scale *= 10
        if scale > 1000:
            return None
    integers = [round(amount * scale) for _, amount in parts]
    divisor = 0
    for amount in integers:
        divisor = math.gcd(divisor, amount)
    divisor = divisor or 1
    integers = [amount // divisor for amount in integers]
    formula = "".join(
        symbol + ("" if amount == 1 else str(amount))
        for (symbol, _), amount in zip(parts, integers, strict=True)
    )
    elements = [symbol for symbol, _ in parts]
    return formula, elements


def extract_elements(value: str) -> list[str]:
    seen: list[str] = []
    for match in ELEMENT_TOKEN.finditer(unicodedata.normalize("NFKC", value or "")):
        symbol = match.group(1)
        if symbol in ELEMENTS and symbol not in seen:
            seen.append(symbol)
    return seen


def formula_terms(text: str) -> list[str]:
    """Extract likely chemical formulas from a question, preserving reduced form."""
    normalized_text = unicodedata.normalize("NFKC", text or "")
    terms: list[str] = []
    for match in FORMULA_CANDIDATE.finditer(normalized_text):
        raw = match.group(1)
        if raw.upper() in FORMULA_ACRONYMS:
            continue
        # Reject code prefixes/suffixes joined with hyphens like CHK-058 or P2P-01.
        start, end = match.span(1)
        if (end < len(normalized_text) and normalized_text[end] == "-" and end + 1 < len(normalized_text) and normalized_text[end + 1].isdigit()):
            continue
        has_lower = any(ch.islower() for ch in raw)
        has_digit = any(ch.isdigit() for ch in raw)
        # Pure uppercase strings without digits/lowercase (e.g. CPU, VIP, CHK, WIN) are almost
        # always acronyms/words rather than chemical formulas unless explicitly allowlisted.
        if not has_lower and not has_digit and raw not in _EXPLICIT_UPPER_FORMULAS:
            continue
        # Reject common tech-slang patterns like B2B, B2C, P2P, K8S, C2C.
        if re.fullmatch(r"[A-Z]\d+[A-Z]", raw) and not has_lower:
            continue
        parsed = parse_formula(raw)
        if parsed is None:
            continue
        formula, elements = parsed
        if len(elements) < 2 or (len(raw) < 3 and not has_digit):
            continue
        if formula.casefold() not in {term.casefold() for term in terms}:
            terms.append(formula)
    return terms


def compact_formula_text(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").casefold()


def _formula_parts(formula: str) -> list[str]:
    parts: list[str] = []
    for elem, count in FORMULA_TOKEN.findall(formula):
        parts.append(elem.casefold())
        if count:
            parts.append(count.casefold())
    return parts or [formula.casefold()]


def formula_boundary_pattern(formula: str) -> re.Pattern[str]:
    parts = _formula_parts(formula)
    body = r"[\s\-–—]*".join(re.escape(part) for part in parts)
    return re.compile(rf"(?<![a-z0-9]){body}(?![a-z0-9])")


def contains_formula_compact(compact: str, formula_lower: str, pattern: re.Pattern[str]) -> bool:
    if formula_lower in compact:
        return bool(pattern.search(compact))
    # Fallback for spaced/hyphenated forms like "Fe-Co-Cr-Ni" or "Al 2 O 3".
    return bool(pattern.search(compact)) if formula_lower[:2] in compact else False


def contains_formula(text: str, formula: str) -> bool:
    compact = compact_formula_text(text)
    return contains_formula_compact(compact, formula.casefold(), formula_boundary_pattern(formula))
