"""Post-check: every money figure or percentage in the final answer must appear in a
tool result or in the seller's own messages. Anything else is flagged as unverified.
Product specs with units (W, ml, mAh…) must come from the seller's messages, and
certifications or properties stated as facts (CE-certified, BPA-free, dishwasher-safe…)
must appear in a tool result or the seller's messages.

A figure counts as verified if some sourced value rounds to it at the precision it is
written in: "47%" matches a tool's 0.4712, "€25" matches 24.98. Rounding is not invention;
a number that matches nothing at any precision is.

That pool check ignores what a number is, so a figure written as VAT or duty ("VAT 20%", "Zoll
5 €", "关税3欧元") must also match a value the sources give as VAT or duty. Otherwise a wrong German
VAT of 20% would pass on any figure that rounds to 20, such as a 19.7% stress-test margin.
"""
from __future__ import annotations

import json
import re

# A written number: "1.299,00" / "1,299.00" (thousands groups) or "26,37" / "26.37".
_N = r"\d{1,3}(?:[.,]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?"
# Money with the symbol before ("€26.37") or after ("26,37 €", the German and French norm), and
# percentages written with a sign or a word ("19 %", "19 Prozent").
NUM = re.compile(
    rf"(?:€|EUR\s?|US\$|\$|USD\s?|¥|CNY\s?)\s?(?P<pre>{_N})"
    rf"|(?<![\d.,])(?P<suf>{_N})\s?(?:€|EUR\b|euros?\b|Euro\b|USD\b|\$|CNY\b|¥|元|欧元|美元|块)(?!\s?\d)"
    rf"|(?<![\d.,])(?P<pct>{_N})\s?(?:%|％|(?:Prozent|percent|per cent|pour cent|por ciento|per cento|procent)\b)",
    re.IGNORECASE,
)

# Product specs (power, capacity, battery, size). Listings invent these readily; they must
# come from the seller's own messages.
UNIT = re.compile(
    r"(\d+(?:[.,]\d+)?)\s?(mAh|Wh|kW|W|V|mL|ml|L|kg|g|cm|mm|rpm|U/min|毫升|毫安时|瓦|伏|升|千克|公斤|克)(?![A-Za-z])"
)

# Certifications and product properties stated as facts. A compliance flag is a requirement,
# not an achievement, so these must come from the seller (or appear verbatim in a tool result).
CLAIMS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bCE[- ]?(?:zertifiziert|certified|geprüft|konform|compliant|marked|gekennzeichnet)\w*",
        r"\b\w*zertifiziert\w*",
        r"\bcertified\b",
        r"\bBPA[- ]?(?:frei|free)\b",
        r"\bRoHS[- ]?(?:konform|compliant)\b",
        r"\bTÜV\b",
        r"\bGS[- ]?(?:geprüft|Zeichen)\b",
        r"spülmaschinen(?:fest|geeignet)\w*",
        r"\bdishwasher[- ]?safe\b",
        r"\bwasserdicht\w*",
        r"\bwaterproof\b",
        r"\bIPX\d\b",
        r"\bwaschbeständig\w*",
        r"\bmaschinenwaschbar\w*",
        r"\bwashable\b",
        r"\balle[n]? Größen\b",
        r"\bone size fits all\b",
        r"\batmungsaktiv\w*",
        r"\bbreathable\b",
        r"\bhypoallergen\w*",
        r"\bantibakteriell\w*",
        r"\bantibacterial\b",
        r"\blanglebig\w*",
        r"\blong[- ]lasting\b",
        r"\bbiologisch abbaubar\w*",
        r"\bbiodegradable\b",
        r"\bumweltfreundlich\w*",
        r"\beco[- ]friendly\b",
        r"\bFDA[- ]?(?:approved|zugelassen)\b",
        # the same claims in the other EU listing languages (FR IT ES NL PL PT SV DA)
        r"\bcertifi(?:é|ée|és|ées|cado|cada|cato|cata|cati(?!on)|erad|eret|ceerd|kowan)\w*",
        r"\b(?:homologu[ée]\w*|omologat\w*|homologad\w*)",
        r"\b(?:sans|sin|senza|sem|bez|geen|utan)\s+BPA\b",
        r"\bBPA[- ]?(?:vrij|fri|libre|free|frei)\b",
        r"\b(?:lave-vaisselle|lavastoviglie|lavavajillas|vaatwasser\w*|zmywark\w*|diskmaskin\w*|opvaskemaskine\w*|lava-?loi[cç]a)\b",
        r"\b(?:étanche|imperm[ée]able|impermeabile|waterdicht|wodoodporn\w*|vattentät|vandtæt|à prova de água|resistente al agua)\b",
        r"\b(?:écologique|ecologico|ecológico|ecol[oó]gic\w*|milieuvriendelijk|ekologiczn\w*|miljövänlig|miljøvenlig|amigo do ambiente)\b",
        r"\b(?:hypoallerg[ée]nique|ipoallergenico|hipoalerg[ée]nico|hypoallergeen|hipoalergiczn\w*)\b",
        r"\b(?:antibact[ée]rien\w*|antibatteric\w*|antibacteriano\w*|antibacterieel|antybakteryjn\w*)\b",
        r"\b(?:biod[ée]gradable|biodegradabile|biologisch afbreekbaar|biodegradowaln\w*)\b",
        r"已(?:通过|获得)[^，。,\s]{0,8}认证",
        r"(?:无|不含)\s?BPA",
    )
]
# "not a certified broker" / "keine zertifizierte Zollberatung" are disclaimers, not claims.
NEGATION = re.compile(r"(?:\bnot|\bno|\bnon|\bkeine?\w*|\bnicht|\bpas|\bniet|\bgeen|\bikke|\binte|\bnão|\bnao|不是|并非|非|\bsu\b|\bsobre\b|\bsur\b|\büber\b|\bueber\b|\babout\b|\bregarding\b|\bzu\b|\bover\b)\W{0,3}(?:\w+\W+){0,1}$", re.IGNORECASE)


def _in_placeholder(text: str, pos: int) -> bool:
    """True when `pos` sits inside a [bracketed placeholder] on its own line."""
    line_start = text.rfind("\n", 0, pos) + 1
    opened = text.rfind("[", line_start, pos)
    return opened != -1 and text.find("]", opened, pos) == -1


# Fields in tool outputs that carry non-quantitative metadata (dates, URLs, directive citations,
# RNG seeds, prior hyper-parameters, explanatory prose footnotes) and must NEVER whitelist numbers.
_SKIP_KEYS = {
    "histogram", "seed", "paths", "snapshot_date", "source_url", "id", "instruction",
    "legal_refs", "caveat", "rule", "why_they_differ", "title", "reasoning", "status",
    "note", "sources", "hs_code", "hs", "description", "known_attributes", "next_question",
}
# Prose keys whose explicit money / percentage tokens (e.g. "12.5%", "EUR 3", "EUR 150") are
# legitimate tool facts, while bare numbers (directives like "2014/30/EU", dates like "12 Aug",
# or "50 tonnes") are ignored so they cannot pollute the verified number pool.
_PROSE_NUM_KEYS = {
    "flag", "plain", "plain_zh", "warnings", "message", "error", "scenario",
    "price_label", "us_range", "us_duty_note", "us_valuation_note", "biggest_risk",
    "multipack", "multipack_zh", "all_countries_ranked", "best", "worst",
    "reference_country", "assumptions_to_replace", "chargeable_weight",
}
_PP_RX = re.compile(r"(?<![\d.,])(\d+(?:\.\d+)?)\s*(?:percentage points?|points?|pp)\b", re.IGNORECASE)
_SPEC_KEYS = {"weight_kg", "chargeable_weight_kg", "dims_cm"}


def _nums_from_prose(text: str) -> list[float]:
    """Only explicit money figures, percentages, and percentage-point deltas from tool prose."""
    out: list[float] = []
    for m in NUM.finditer(text):
        raw = m.group("pre") or m.group("suf") or m.group("pct")
        for r in _readings(raw):
            out.append(abs(float(r)))
    for m in _PP_RX.finditer(text):
        out.append(abs(float(m.group(1))))
    return out


def _tool_numbers(obj) -> list[float]:
    """Quantitative figures from tool results only — never dates, URLs, directive numbers, or footnotes."""
    out: list[float] = []

    def num(v) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    def walk(o, key: str | None = None) -> None:
        if isinstance(o, dict):
            # Provenance row: keep only its actual value (skip return_beta prior param 92 and metadata notes/dates)
            if "key" in o and "value" in o and "snapshot_date" in o:
                if o.get("key") != "return_beta" and num(o.get("value")):
                    out.append(abs(float(o["value"])))
                if o.get("key") == "eu_flat_duty_per_category":
                    out.append(150.0)  # statutory EU IOSS / flat-duty intrinsic-value ceiling
                return
            for k, v in o.items():
                if k in _SKIP_KEYS:
                    continue
                if k == "monte_carlo" and isinstance(v, dict):
                    if v.get("floor_price_95") is not None:
                        out.append(95.0)
                    if v.get("p5_margin") is not None:
                        out.append(5.0)
                    walk(v, key=None)
                    continue
                if k == "us_scenarios" and isinstance(v, dict):
                    for sk, sv in v.items():
                        for d in re.findall(r"\d+(?:_\d+)?", sk):
                            out.append(float(d.replace("_", ".")))
                        if num(sv):
                            out.append(abs(float(sv)))
                    continue
                if k == "stress" and isinstance(v, dict):
                    # display.stress maps scenario label -> formatted percentage
                    for sk, sv in v.items():
                        out.extend(_nums_from_prose(sk))
                        if isinstance(sv, str):
                            out.extend(_nums_from_prose(sv))
                    continue
                if k in _PROSE_NUM_KEYS:
                    walk(v, key=k)
                else:
                    walk(v, key=None)
        elif isinstance(o, list):
            for v in o:
                walk(v, key=key)
        elif num(o):
            out.append(abs(float(o)))
        elif isinstance(o, str):
            out.extend(_nums_from_prose(o))

    walk(obj)
    return out


_UNIT_FAMILY = {
    "kg": "mass", "g": "mass", "千克": "mass", "公斤": "mass", "克": "mass",
    "cm": "length", "mm": "length",
    "ml": "volume", "mL": "volume", "L": "volume", "毫升": "volume", "升": "volume",
}


def _tool_spec_numbers(tool_results: list) -> dict[str, list[float]]:
    """Physical spec values computed by tools (e.g. volumetric chargeable weight, box dimensions),
    keyed by unit family so a mass conversion (0.6 kg -> 600 g) never whitelists 600W."""
    out: dict[str, list[float]] = {"mass": [], "length": []}

    def num(v) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    def walk(o) -> None:
        if isinstance(o, dict):
            for k, v in o.items():
                if k in _SPEC_KEYS:
                    if num(v):
                        val = abs(float(v))
                        if k.endswith("_kg"):
                            out["mass"].extend([val, val * 1000.0])
                    elif isinstance(v, list):
                        for item in v:
                            if num(item):
                                val = abs(float(item))
                                out["length"].extend([val, val * 10.0])
                elif k not in _SKIP_KEYS:
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(tool_results)
    return out


def _raw_numbers(obj) -> list[float]:
    if isinstance(obj, str):
        return [abs(float(m.group())) for m in re.finditer(r"-?\d+(?:\.\d+)?", obj)]
    return _tool_numbers(obj)


def _decimals(raw: str) -> int:
    return len(raw.split(".")[1]) if "." in raw else 0


def _readings(raw: str) -> list[str]:
    """Plausible readings of a written number, normalised to a '.' decimal point.

    "1.299,00" -> 1299.00; "26,37" -> 26.37. With one separator and exactly three digits after
    it ("1,299" / "1.299") the text is ambiguous between a decimal and a thousands group, so both
    readings are returned and either may match a sourced value.
    """
    if "." in raw and "," in raw:
        dec = "." if raw.rfind(".") > raw.rfind(",") else ","
        return [raw.replace("," if dec == "." else ".", "").replace(dec, ".")]
    sep = "," if "," in raw else "." if "." in raw else None
    if sep is None:
        return [raw]
    parts = raw.split(sep)
    if len(parts) > 2:
        return [raw.replace(sep, "")]  # "1.299.000"
    out = [raw.replace(sep, ".")]
    if len(parts[1]) == 3:
        out.append(raw.replace(sep, ""))
    return out


def _matches(raw: str, pool: list[float]) -> bool:
    for r in _readings(raw):
        d = min(_decimals(r), 2)
        v = round(float(r), d)
        if any(abs(round(a, d) - v) < 1e-9 for a in pool):
            return True
    return False


# Labelled facts. The pool check above strips numbers of their meaning, so "VAT 20%" passes for
# Germany whenever any figure (a 19.7% stress margin) rounds to 20. A figure written next to one of
# these labels must instead match a value sourced *as* that thing.
# Chinese labels sit outside the word boundaries: 关税为 has no boundary between 税 and 为.
LABELS = {
    "vat": re.compile(r"(?<!\w)(?:VAT|MwSt\.?|Mehrwertsteuer|Umsatzsteuer|TVA|IVA|BTW|moms)(?!\w)|增值税", re.IGNORECASE),
    "duty": re.compile(
        r"(?<!\w)(?:dut(?:y|ies)|Zoll\w*|droits? de douane|dazi[oi]?|aranceles?|derechos? de aduana|cło|cła)(?!\w)|关税",
        re.IGNORECASE,
    ),
}
_KEY_LABEL = {"vat": re.compile(r"vat", re.I), "duty": re.compile(r"duty|301", re.I)}
# A different subject between label and figure ("VAT, target price €26.37") breaks the link.
_STOP = re.compile(r"[,;!?。，；、\n)）]|\b(?:not|nicht|pas|non|no|and|und|et|or|oder|ou)\b|和|及|与|\.\s|\b(?:price|Preis|prix|prezzo|precio|cost|Kosten|fee|Gebühr|margin|Marge|profit|"
                   r"Gewinn|target|Ziel)\b|价格|售价|成本|利润|毛利", re.IGNORECASE)
# Words that may sit between a figure and a label after it ("€3 flat duty") without the figure
# being that label's value ("€26.37 incl. VAT" is a price, not a VAT amount).
_NOT_OF = {"incl", "inkl", "including", "inclusive", "excl", "exkl", "excluding", "plus", "zzgl", "ttc", "ht", "with",
           "mit", "avec", "con", "after", "before", "nach", "vor", "and", "und", "et", "y", "e", "or", "oder", "ou",
           "o", "net", "netto", "brutto", "gross", "of", "on", "auf", "sur", "su", "in", "for", "für", "pour", "para",
           "the", "a", "an", "der", "die", "das", "le", "la", "les", "il", "el", "de", "des",
           "含", "不含", "税前", "税后", "和", "及"}
# Same line only, at most two short words ("€3 EU flat duty"; Chinese, unspaced: "€3 固定关税").
_AFTER = re.compile(r"[ \t]*(?:([^\W\d]+)\.?[ \t]+)?(?:([^\W\d]+)\.?[ \t]*)?$")
_CJK = re.compile(r"[㐀-鿿]")
# A threshold next to a label is a limit, not the label's value: "duty ceiling of EUR 150", "关税：≤€150".
_LIMIT_BEFORE = re.compile(r"[<>≤≥]|\b(?:above|below|over|under|up to|exceed\w*|über|unter|bis|jusqu|au-dessus|"
                           r"en dessous|sopra|sotto|hasta|más de|menos de)\b|超过|低于|以下|以上|不超过", re.IGNORECASE)
_LIMIT_AFTER = re.compile(r"\s?(?:\w+\s)?(?:ceiling|threshold|limit|cap|Grenze|Schwelle|seuil|soglia|umbral)\b|^\s?的?(?:上限|门槛|起征点)",
                          re.IGNORECASE)


def _label_of(text: str, start: int, end: int, before: int = 20, loose: bool = False) -> str | None:
    """The label a figure at text[start:end] is written as, if any (the nearer one wins).

    `loose` (for sourced text only, where a wider reading can only accept more) also links a label
    up to 24 characters after the figure across any words: "12.5% Section 301 duty".
    """
    best: tuple[int, str] | None = None
    if _LIMIT_BEFORE.search(text[max(0, start - 12):start]) or re.match(r"\s?(?:以下|以上|以内)", text[end:]):
        return None
    for name, rx in LABELS.items():
        window = text[max(0, start - before):start]
        hits = list(rx.finditer(window))
        if hits:
            gap = window[hits[-1].end():]
            if not re.search(r"\d", gap) and not _STOP.search(gap) and (best is None or len(gap) < best[0]):
                best = (len(gap), name)
        m = rx.search(text, end, end + (24 if loose else 14))
        if m:
            gap = text[end:m.start()]
            w = _AFTER.fullmatch(gap)
            words = [x for x in (w.groups() if w else ()) if x]
            fine = w is not None and all(x.lower() not in _NOT_OF and not (_CJK.search(x) and len(x) > 2) for x in words)
            if loose and not fine:
                fine = not _STOP.search(gap) and not re.search(r"[€$¥%]", gap)
            if fine and not _LIMIT_AFTER.match(text, m.end()) and (best is None or len(gap) < best[0]):
                best = (len(gap), name)
    return best[1] if best else None


def _labelled_values(sources: list) -> dict[str, dict[str, list[float]]]:
    """Values each source gives *as* VAT or duty, split into money amounts and percentages.

    Structured fields count as money, and as a rate too when below 1 (0.19 -> 19%). Rates named
    in a snake_case key (list_duty_7_5 -> 7.5%) and labelled prose ("VAT 17%", "EUR 3 duty") add to
    the side their written form says.
    """
    out = {k: {"money": [], "pct": []} for k in LABELS}

    def num(v) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool)

    def add_value(name: str, v: float) -> None:
        out[name]["money"].append(v)
        if abs(v) < 1:
            out[name]["pct"].append(v * 100)

    def walk(o) -> None:
        if isinstance(o, dict):
            for name, rx in _KEY_LABEL.items():
                if isinstance(o.get("key"), str) and rx.search(o["key"]) and num(o.get("value")):
                    add_value(name, float(o["value"]))
            for k, v in o.items():
                if k in _SKIP_KEYS:
                    continue
                for name, rx in _KEY_LABEL.items():
                    if rx.search(k):
                        if num(v):
                            add_value(name, float(v))
                        if re.fullmatch(r"[a-z0-9_]+", k):  # field names, not display labels
                            out[name]["pct"].extend(float(d.replace("_", ".")) for d in re.findall(r"\d+(?:_\d+)?", k))
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str):
            for m in NUM.finditer(o):
                name = _label_of(o, m.start(), m.end(), before=40, loose=True)
                if name:
                    raw = m.group("pre") or m.group("suf") or m.group("pct")
                    out[name]["pct" if m.group("pct") else "money"].extend(float(r) for r in _readings(raw))

    walk(sources)
    return out


def _unit_numbers(user_texts: list[str], tool_results: list) -> tuple[list[float], dict[str, list[float]]]:
    """Numbers that may justify physical product specs (W, ml, mAh, g, kg, cm...).

    Returns (raw_seller_numbers, converted_by_family). Unit conversions (0.6 kg <-> 600 g,
    30 cm <-> 300 mm, 500 ml <-> 0.5 L) only apply within their own physical dimension so
    0.6 kg never whitelists 600W. Compliance directives, dates, and footnotes are excluded.
    """
    by_family = _tool_spec_numbers(tool_results)
    by_family.setdefault("volume", [])
    raw_nums: list[float] = []
    for text in user_texts:
        for m in re.finditer(r"\d+(?:[.,]\d+)?", text):
            for r in _readings(m.group()):
                raw_nums.append(abs(float(r)))
        for m in UNIT.finditer(text):
            v = abs(float(m.group(1).replace(",", ".")))
            u = m.group(2)
            if u in ("kg", "千克", "公斤"):
                by_family["mass"].extend([v, v * 1000.0])
            elif u in ("g", "克"):
                by_family["mass"].extend([v, v / 1000.0])
            elif u == "cm":
                by_family["length"].extend([v, v * 10.0])
            elif u == "mm":
                by_family["length"].extend([v, v / 10.0])
            elif u in ("L", "升"):
                by_family["volume"].extend([v, v * 1000.0])
            elif u in ("ml", "mL", "毫升"):
                by_family["volume"].extend([v, v / 1000.0])
    return raw_nums, by_family


def check(
    answer: str,
    tool_results: list,
    user_texts: list[str],
    *,
    prior_assistant_texts: list[str] | None = None,
) -> list[str]:
    values: list[float] = []
    for src in tool_results:
        values.extend(_tool_numbers(src))
    for text in user_texts:
        values.extend(_raw_numbers(text))
    # Prior assistant messages are only consulted for plain numeric follow-ups when NO tool ran this turn,
    # and NEVER for product specs (UNIT) or certification/property claims (CLAIMS).
    num_values = list(values)
    if not tool_results and prior_assistant_texts:
        for text in prior_assistant_texts:
            num_values.extend(_nums_from_prose(text))
    as_pct = num_values + [v * 100 for v in num_values]  # ratios (0.25) may be written as 25%
    labelled = _labelled_values([*tool_results, *user_texts])

    unverified = []
    for m in NUM.finditer(answer):
        is_pct = m.group("pct") is not None
        raw = m.group("pre") or m.group("suf") or m.group("pct")
        if not _matches(raw, as_pct if is_pct else num_values):
            unverified.append(m.group(0).strip())
            continue
        name = _label_of(answer, m.start(), m.end())
        # Only judged when the sources say something about that label; otherwise the pool check stands.
        if name and (labelled[name]["money"] or labelled[name]["pct"]):
            if not _matches(raw, labelled[name]["pct" if is_pct else "money"]):
                unverified.append(m.group(0).strip())

    raw_spec, fam_spec = _unit_numbers(user_texts, tool_results)
    for m in UNIT.finditer(answer):
        raw = m.group(1).replace(",", ".")
        d = min(_decimals(raw), 2)
        v = round(float(raw), d)
        fam = _UNIT_FAMILY.get(m.group(2))
        pool = raw_spec + (fam_spec.get(fam, []) if fam else [])
        if not any(abs(round(a, d) - v) < 1e-9 for a in pool):
            unverified.append(m.group(0).strip())

    sourced_text = "\n".join(
        t if isinstance(t, str) else json.dumps(t, ensure_ascii=False) for t in [*tool_results, *user_texts]
    ).lower()
    covered: list[tuple[int, int]] = []
    for rx in CLAIMS:
        for m in rx.finditer(answer):
            if any(s <= m.start() < e or s < m.end() <= e for s, e in covered):
                continue  # already reported as part of a longer claim
            if NEGATION.search(answer[max(0, m.start() - 24):m.start()]):
                continue
            if _in_placeholder(answer, m.start()):
                continue  # "[Spülmaschinenfest: bitte bestätigen]" asks the seller; it claims nothing
            if m.group(0).lower() not in sourced_text:
                unverified.append(m.group(0).strip())
                covered.append(m.span())
    return sorted(set(unverified))
