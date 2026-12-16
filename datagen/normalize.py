"""One written form for words that were heard right but can be written in more than one way.

Used by the word error rate of the audio condition (datagen/audio.py) and by the scorer's title match
(eval/scorer.py), on both sides alike, so a difference in writing is not counted as an error. A word that was
heard wrong ("Fine" -> "Find") stays different. Whisper's own evaluation normalizer does the same kind of thing;
this one is small, written out, and tested (tests/test_normalize.py).

What is put in one form:

- case, punctuation, and accents: "Gözde" = "gozde", "Çağrı" = "cagri" (ı -> i);
- contractions: "I'll" = "I will", "don't" = "do not", "it's" = "it is";
- hyphens and common open compounds: "follow-up" = "follow up" = "followup", "sign-up" = "signup",
  "log in" = "login", "e-mail" = "email";
- dotted acronyms and times: "A.P.I." = "API", "3pm" = "3 p.m." = "3 PM";
- fillers are dropped: "um", "uh", "erm", "hmm", ...;
- British and American spelling: "colour" = "color", "prioritise" = "prioritize", "cancelled" = "canceled";
- numbers: "eleventh" = "11th" = "11 th"; "twenty-one" = "21"; after a month the day is a plain number
  ("December 11" = "December eleventh" = "December 11th"); "five hundred" = "500"; "1,000" = "one thousand";
  "twenty twenty six" = "two thousand twenty six" = "2026"; "3.5" = "three point five";
- symbols: "50%" = "fifty percent", "$500" = "five hundred dollars", "&" = "and";
- a few spellings of the same word: "okay" = "OK", "alright" = "all right", "gonna" = "going to".

Not covered, on purpose: word order ("December 11" against "the 11th of December"), and words that sound alike
but differ ("there" / "their"): those stay errors.
"""
from __future__ import annotations

import re
import unicodedata

_UNITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
          "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_UNIT_ORD = ["zeroth", "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth",
             "tenth", "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth", "seventeenth",
             "eighteenth", "nineteenth"]
_TENS_WORDS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
TENS = {w: 10 * i for i, w in enumerate(_TENS_WORDS) if w}
UNITS = {w: n for n, w in enumerate(_UNITS)}
CARDINAL = UNITS | TENS
ORDINAL = {w: n for n, w in enumerate(_UNIT_ORD)} | {w[:-1] + "ieth": n for w, n in TENS.items()}
SCALES = {"hundred": 100, "thousand": 1000}
ORDINAL_SCALES = {"hundredth": 100, "thousandth": 1000}

CONTRACTIONS = {
    "i'm": "i am", "you're": "you are", "we're": "we are", "they're": "they are",
    "i've": "i have", "you've": "you have", "we've": "we have", "they've": "they have",
    "i'll": "i will", "you'll": "you will", "we'll": "we will", "they'll": "they will", "he'll": "he will",
    "she'll": "she will", "it'll": "it will", "that'll": "that will",
    "i'd": "i would", "you'd": "you would", "we'd": "we would", "they'd": "they would", "he'd": "he would",
    "she'd": "she would",
    "it's": "it is", "that's": "that is", "what's": "what is", "there's": "there is", "here's": "here is",
    "he's": "he is", "she's": "she is", "who's": "who is", "where's": "where is", "how's": "how is",
    "let's": "let us",
    "don't": "do not", "doesn't": "does not", "didn't": "did not", "can't": "can not", "cannot": "can not",
    "won't": "will not", "isn't": "is not", "aren't": "are not", "wasn't": "was not", "weren't": "were not",
    "haven't": "have not", "hasn't": "has not", "hadn't": "had not", "shouldn't": "should not",
    "wouldn't": "would not", "couldn't": "could not", "mustn't": "must not", "needn't": "need not",
    "gonna": "going to", "wanna": "want to", "gotta": "got to",
}
FILLERS = frozenset({"um", "umm", "uh", "uhh", "uhm", "erm", "er", "ah", "hmm", "hm", "mm", "mmm", "mhm"})
# British -> American, as whisper (small.en) writes them. A list, not a rule: "-ise" -> "-ize" would also hit
# "promise", "otherwise", "advertise".
SPELLING = {
    "colour": "color", "colours": "colors", "favourite": "favorite", "behaviour": "behavior", "centre": "center",
    "organise": "organize", "organised": "organized", "organising": "organizing",
    "prioritise": "prioritize", "prioritised": "prioritized", "prioritising": "prioritizing",
    "finalise": "finalize", "finalised": "finalized", "realise": "realize", "realised": "realized",
    "recognise": "recognize", "summarise": "summarize", "optimise": "optimize", "customise": "customize",
    "standardise": "standardize", "analyse": "analyze", "analysed": "analyzed", "licence": "license",
    "cancelled": "canceled", "cancelling": "canceling", "labelled": "labeled", "labelling": "labeling",
    "travelled": "traveled", "modelling": "modeling", "catalogue": "catalog", "programme": "program",
    "okay": "ok", "alright": "all right",
    "jan": "january", "feb": "february", "mar": "march", "apr": "april", "jun": "june", "jul": "july",
    "aug": "august", "sep": "september", "sept": "september", "oct": "october", "nov": "november",
    "dec": "december",
}
# Open compounds written as one word, with a space or with a hyphen.
COMPOUNDS = {
    ("follow", "up"): "followup", ("sign", "up"): "signup", ("sign", "in"): "signin", ("sign", "off"): "signoff",
    ("log", "in"): "login", ("log", "out"): "logout", ("set", "up"): "setup", ("e", "mail"): "email",
    ("front", "end"): "frontend", ("back", "end"): "backend", ("check", "in"): "checkin",
    ("kick", "off"): "kickoff", ("roll", "out"): "rollout", ("hand", "off"): "handoff",
    ("work", "flow"): "workflow", ("data", "base"): "database", ("dead", "line"): "deadline",
    ("road", "map"): "roadmap", ("check", "list"): "checklist", ("to", "do"): "todo", ("on", "boarding"): "onboarding",
    ("dash", "board"): "dashboard", ("time", "line"): "timeline",
    ("per", "cent"): "percent",
}
CURRENCY = {"$": "dollars", "€": "euros", "£": "pounds"}
MONTHS = frozenset({"january", "february", "march", "april", "may", "june", "july", "august", "september",
                    "october", "november", "december"})


def fold_accents(text: str) -> str:
    """Accents dropped: "Gözde" -> "Gozde", "Çağrı" -> "Cagri". Dotless ı and İ become i."""
    text = text.replace("ı", "i").replace("İ", "I")
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def _prepare(text: str) -> str:
    """Text-level rewrites before splitting into words."""
    text = fold_accents(text).lower()
    text = re.sub(r"\b((?:[a-z]\.){2,})", lambda m: m.group(1).replace(".", ""), text)   # a.p.i. -> api, p.m.
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)                                         # 1,000 -> 1000
    text = re.sub(r"(?<=\d)\.(?=\d)", " point ", text)                                      # 3.5 -> 3 point 5
    text = re.sub(r"([$€£])\s*(\d[\d ]*)", lambda m: f"{m.group(2)} {CURRENCY[m.group(1)]}", text)
    text = text.replace("%", " percent ").replace("&", " and ")
    text = re.sub(r"(?<=\d)(am|pm)\b", r" \1", text)                                        # 3pm -> 3 pm
    text = re.sub(r"(?<=[a-z0-9])[-‐–—/](?=[a-z0-9])", " ", text)                           # follow-up -> follow up
    text = text.replace("’", "'")
    return text


def _is_number_word(t: str) -> bool:
    return t in CARDINAL or t in ORDINAL or t in SCALES or t in ORDINAL_SCALES


def _number_run(tokens: list[str], i: int) -> tuple[str, int] | None:
    """A run of number words starting at tokens[i] -> (its digits, e.g. "521" or "21th", tokens used)."""
    t0 = tokens[i]
    nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
    # years said in pairs: "twenty twenty six", "nineteen ninety"
    if t0 in ("nineteen", "twenty") and (nxt in TENS or nxt in ("ten", "eleven", "twelve", "thirteen", "fourteen",
                                                                 "fifteen", "sixteen", "seventeen", "eighteen")):
        rest = _number_run(tokens, i + 1)
        if rest and rest[0].isdigit() and 10 <= int(rest[0]) <= 99:
            return str(CARDINAL[t0] * 100 + int(rest[0])), 1 + rest[1]
    total, current, used, ordinal = 0, None, 0, False
    j = i
    while j < len(tokens):
        t = tokens[j]
        if t == "a" and current is None and j + 1 < len(tokens) and tokens[j + 1] in SCALES:
            current = 1                                     # "a hundred"
        elif t == "and" and current is not None and current % 100 == 0 and current > 0 and j + 1 < len(tokens) \
                and tokens[j + 1] in CARDINAL | ORDINAL:
            pass                                            # "five hundred and twenty"
        elif t in CARDINAL or t in ORDINAL:
            value = CARDINAL.get(t, ORDINAL.get(t))
            c = current or 0
            fits = (value < 10 and c % 10 == 0 and (c == 0 or c % 100 >= 20 or c % 100 == 0)) or \
                   (value >= 10 and c % 100 == 0)
            if current is not None and not fits:
                break
            current = c + value
            ordinal = t in ORDINAL
        elif t in SCALES or t in ORDINAL_SCALES:
            if current is None:
                break
            scale = SCALES.get(t, ORDINAL_SCALES.get(t))
            if scale == 1000:
                total += current * 1000
                current = 0
            else:
                current *= 100
            ordinal = t in ORDINAL_SCALES
        else:
            break
        j += 1
        used += 1
        if ordinal:
            break
    if current is None:
        return None
    value = total + current
    return (f"{value}th" if ordinal else str(value)), used


def canonical(tokens: list[str]) -> list[str]:
    """Contractions, fillers, spellings, compounds and numbers in one form (see the module docstring)."""
    words: list[str] = []
    for t in tokens:
        if t in FILLERS:
            continue
        words.extend(CONTRACTIONS.get(t, SPELLING.get(t, t)).split())
    out: list[str] = []
    i = 0
    while i < len(words):
        t = words[i]
        nxt = words[i + 1] if i + 1 < len(words) else ""
        if (t, nxt) in COMPOUNDS:
            out.extend(COMPOUNDS[(t, nxt)].split())
            i += 2
            continue
        if t.isdigit() and nxt in ("st", "nd", "rd", "th"):
            out.append(f"{t}th")
            i += 2
            continue
        m = re.fullmatch(r"(\d+)(st|nd|rd|th)", t)
        if m:
            out.append(f"{m.group(1)}th")
            i += 1
            continue
        if t.isdigit() and nxt in SCALES:                    # "5 hundred" (rare, but whisper mixes)
            out.append(str(int(t) * SCALES[nxt]))
            i += 2
            continue
        if _is_number_word(t) or (t == "a" and nxt in SCALES):
            run = _number_run(words, i)
            if run:
                out.append(run[0])
                i += run[1]
                continue
        out.append(t)
        i += 1
    # a day after a month name is read as an ordinal and written either way: "December 11" = "December 11th"
    return [w[:-2] if w.endswith("th") and w[:-2].isdigit() and k and out[k - 1] in MONTHS else w
            for k, w in enumerate(out)]


def normalize_words(text: str, canonical_form: bool = True) -> list[str]:
    """Words of `text`. Raw (canonical_form=False): lower case and punctuation removed, an apostrophe inside a
    word kept, letters with accents kept whole ("gözde"). Canonical: everything in the module docstring."""
    if not canonical_form:
        return re.findall(r"[^\W_]+(?:'[^\W_]+)*", text.lower())
    return canonical(re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)*", _prepare(text)))
