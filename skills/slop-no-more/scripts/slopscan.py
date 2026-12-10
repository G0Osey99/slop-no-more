#!/usr/bin/env python3
"""slopscan: deterministic scanner for AI-writing patterns, plus a meaning-lock diff.

Standard library only. It measures surface and sentence-level patterns that
human editors and published studies associate with LLM prose. It does NOT
estimate the probability that a text was written by AI; a clean scan means the
measured patterns sit inside the range seen in human writing, nothing more.

Usage:
  slopscan.py scan FILE [--genre auto|academic|professional|general|casual|reflection|fiction] [--json] [--top N]
  slopscan.py diff ORIGINAL REWRITE [--genre ...] [--protect "term, term" | --protect terms.txt] [--json]
  scan and diff also take hard limits (checked on the scanned text / the rewrite):
      --words 375 | --words 300-375   --pages 2-3   --sentences =3
      Bare numbers are maxima. Use =N for an exact count.
      --strict exits 1 on preference violations, failed limits, absent protected terms, or
      literal changes (dropped names, numbers, references, or flattened lists), or a length
      change above 20% with no explicit limit (override with --max-change PCT).
  and apply preferences.md (this skill's folder, then $SLOP_NO_MORE_PREFS,
  ~/.config/slop-no-more/preferences.md, or ~/.claude/slop-no-more/preferences.md):
      SLOP_NO_MORE_BUNDLED_PREFS=1 skips every personal preference file
      --prefs FILE adds an override file (repeatable); --no-prefs ignores the defaults
  slopscan.py outline FILE          # first and last sentence of every paragraph (outline test, endings)
  slopscan.py overlap PAPER SOURCE [SOURCE ...] [--min 8]   # unquoted draft wording shared with readings
  slopscan.py profile SAMPLE DRAFT  # how the draft differs from a sample of the author's own writing
  slopscan.py verify ORIGINAL REWRITE [--mode rewrite|polish|own] [--words ...] [--json]
                                    # one gate: auto-protected literals, structure, length, under-/over-edit
  slopscan.py version               # print the skill version
  slopscan.py doctor [--check]      # environment and version check, optional GitHub release check
  slopscan.py prefs                 # print preferences files and effective rules; missing defaults are fine

Genre aliases: essay = general, email = professional, post = casual. Each genre has its own human
bands and its own set of scored checks (data/human_bands.json; INFO_IN below).

FILE may be "-" for stdin. Plain text, Markdown, or .docx (body text only; convert PDFs to text first). Blank lines separate paragraphs;
a block whose lines each end a sentence (Word exports) is read one paragraph per line.
"""
import argparse
import json
import math
import os
import re
import statistics
import sys
import unicodedata
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
LEX_PATH = os.path.join(HERE, "..", "data", "lexicon.json")

# Index bands from the calibration-v2 tune split (benchmark/calibration_v2: ~450-word samples, 1,340 texts,
# human pre-2022 vs 2025-2026 GPT, Gemini, Claude, DeepSeek and others, six genres): human p75 2.3,
# human p90 6.7, AI median 16.3. Held-out AUC 0.92 overall (fiction 0.80, the other genres 0.92-1.00).
# The index is a count of patterns, not a probability of AI authorship.
BANDS = [(2.5, "typical human range"), (7.0, "upper human range"), (16.0, "moderate"), (float("inf"), "heavy")]

GENRES = ("academic", "professional", "general", "casual", "reflection", "fiction")
GENRE_ALIAS = {"essay": "general", "email": "professional", "post": "casual"}

# Checks reported as [info] (weight 0) in the genres listed. A check scores in a genre only if, on
# held-out texts of that genre, AI fires it at least 2x as often as human text, at least 5 points
# more often, and on no more than 10% of human texts (calibration v2, references/evidence.md).
INFO_IN = {k: set(GENRES) for k in (
    "alliteration", "fiction_ai_vocabulary", "fiction_stock_phrases", "moralizing_cues", "narrow_punctuation",
    "noun_rider", "over_chained", "rather_than_cluster", "same_length_runs", "stacked_hedges", "stance_labels",
    "summary_closer", "vague_attribution",
)}
INFO_IN["abstract_noun_of"] = {"academic"}
INFO_IN["ai_vocabulary"] = {"academic", "general"}
INFO_IN["bold_label_lists"] = {"reflection", "fiction"}
INFO_IN["chatbot_residue"] = {"academic", "professional", "casual", "reflection", "fiction"}
INFO_IN["colon_reveal"] = {"academic", "professional", "general", "casual"}
INFO_IN["common_ai_words_cluster"] = {"academic", "general", "fiction"}
INFO_IN["connective_openers"] = {"professional", "general", "casual", "reflection", "fiction"}
INFO_IN["copula_avoidance"] = {"casual", "fiction"}
INFO_IN["dash_density"] = {"casual"}
INFO_IN["decorative_bold"] = {"fiction"}
INFO_IN["dramatic_fragments"] = {"academic", "professional", "casual", "reflection", "fiction"}
INFO_IN["emoji"] = {"academic", "reflection", "fiction"}
INFO_IN["flat_sentence_rhythm"] = {"academic", "fiction"}
INFO_IN["ing_heavy"] = {"fiction"}
INFO_IN["ing_rider"] = {"fiction"}
INFO_IN["not_x_but_y"] = {"academic"}
INFO_IN["paired_modifiers"] = {"professional", "fiction"}
INFO_IN["paragraph_kickers"] = {"academic", "general", "casual", "reflection", "fiction"}
INFO_IN["recap_ending"] = {"academic", "professional", "casual", "reflection", "fiction"}
INFO_IN["repeated_opener"] = {"academic", "general", "casual", "reflection", "fiction"}
INFO_IN["self_answered_question"] = {"academic", "professional", "general", "casual", "fiction"}
INFO_IN["sentence_ceiling"] = {"professional", "general", "reflection", "fiction"}
INFO_IN["sentence_floor"] = {"academic", "professional", "casual", "fiction"}
INFO_IN["short_even_paragraphs"] = {"reflection", "fiction"}
INFO_IN["short_paragraph_endings"] = {"academic", "professional", "casual", "reflection", "fiction"}
INFO_IN["signposting"] = {"academic", "professional", "reflection", "fiction"}
INFO_IN["stock_phrases"] = {"academic"}
INFO_IN["templated_frames"] = {"academic", "professional", "general", "casual", "reflection"}
INFO_IN["title_case_headings"] = {"professional"}
INFO_IN["uniform_paragraphs"] = {"academic", "fiction"}

ABBREV = r"(?:Mr|Mrs|Ms|Dr|Prof|Sr|Jr|St|vs|etc|e\.g|i\.e|cf|al|Gen|Ex|Lev|Num|Deut|Josh|Judg|Sam|Kgs|Chr|Neh|Esth|Ps|Prov|Eccl|Isa|Jer|Lam|Ezek|Dan|Hos|Obad|Mic|Nah|Hab|Zeph|Hag|Zech|Mal|Matt|Mk|Lk|Jn|Rom|Cor|Gal|Eph|Phil|Col|Thess|Tim|Tit|Philem|Heb|Jas|Pet|Rev|No|Vol|pp|p|Fig|Eq|ch|Inc|Co|Ltd|Corp|U\.S|a\.m|p\.m|approx|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"


def load_bands():
    path = os.path.join(HERE, "..", "data", "human_bands.json")
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except OSError:
        return {}


def load_lex():
    with open(LEX_PATH, encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------- text utils

# Invisible or look-alike characters that ride along in pasted text (web pages, PDFs, chat apps, Word).
# They break word matching here and in other tools; nothing shows they are AI watermarks.
INVISIBLE = {
    "\u200b": "ZERO WIDTH SPACE", "\u200c": "ZERO WIDTH NON-JOINER", "\u200d": "ZERO WIDTH JOINER",
    "\u2060": "WORD JOINER", "\ufeff": "BYTE ORDER MARK", "\u00ad": "SOFT HYPHEN", "\u180e": "MONGOLIAN VOWEL SEPARATOR",
    "\u202a": "LEFT-TO-RIGHT EMBEDDING", "\u202b": "RIGHT-TO-LEFT EMBEDDING", "\u202c": "POP DIRECTIONAL FORMATTING",
    "\u202d": "LEFT-TO-RIGHT OVERRIDE", "\u202e": "RIGHT-TO-LEFT OVERRIDE", "\u2066": "LEFT-TO-RIGHT ISOLATE",
    "\u2067": "RIGHT-TO-LEFT ISOLATE", "\u2068": "FIRST STRONG ISOLATE", "\u2069": "POP DIRECTIONAL ISOLATE",
    "\u200e": "LEFT-TO-RIGHT MARK", "\u200f": "RIGHT-TO-LEFT MARK",
}
ODD_SPACES = {"\u00a0": "NO-BREAK SPACE", "\u202f": "NARROW NO-BREAK SPACE", "\u2007": "FIGURE SPACE",
              "\u2009": "THIN SPACE", "\u200a": "HAIR SPACE", "\u3000": "IDEOGRAPHIC SPACE"}


def invisible_chars(text):
    """Counter of invisible characters by name. Joiners between non-Latin letters (Persian, Indic scripts)
    or inside emoji sequences, and bidi marks next to right-to-left letters, are legitimate and not counted."""
    c = Counter()
    for i, ch in enumerate(text):
        if ch not in INVISIBLE:
            continue
        prev = text[i - 1] if i else ""
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if ch in "\u200c\u200d" and any(_joinable(x) for x in (prev, nxt)):
            continue
        if ch in "\u200e\u200f\u2066\u2067\u2068\u2069" and any(0x0590 <= ord(x or " ") <= 0x08ff for x in (prev, nxt)):
            continue
        c[INVISIBLE[ch]] += 1
    return c


def _joinable(ch):
    """A neighbour that makes a joiner legitimate: a letter outside Latin/Greek/Cyrillic/Armenian, an emoji or
    symbol, a variation selector, or a skin-tone modifier."""
    if not ch:
        return False
    cat = unicodedata.category(ch)
    return (cat.startswith("L") and ord(ch) > 0x058f) or cat in ("So", "Sk", "Mn") or 0xfe00 <= ord(ch) <= 0xfe0f


def odd_spaces(text):
    return Counter(ODD_SPACES[ch] for ch in text if ch in ODD_SPACES)


def normalize(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(ch for ch in text if ch not in INVISIBLE)
    text = "".join(" " if ch in ODD_SPACES else ch for ch in text)
    text = text.replace("’", "'").replace("‘", "'")
    text = text.replace("“", '"').replace("”", '"')
    return text


def strip_markup(text):
    """Remove code blocks, inline code, URLs, and markdown emphasis for prose stats."""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"`[^`]*`", " ", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"\*\*|__", "", text)
    return text


def paragraphs(text):
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    out = []
    for p in paras:
        lines = [l for l in p.split("\n") if l.strip()]
        # One paragraph per line when every prose line ends a sentence and is paragraph-sized on its
        # own (single-newline paragraphs, as in text copied from Word). Hard-wrapped prose breaks
        # mid-sentence, and one-sentence-per-line Markdown has short one-sentence lines.
        prose_lines = [l for l in lines if not (is_heading(l) or is_list_item(l))]
        per_line = len(prose_lines) >= 2 and all(
            re.search(r"[.!?][\"')\]]*\s*$", l) and (len(sentences(l)) >= 2 or len(words_of(l)) >= 25) for l in prose_lines)
        # treat short label/heading lines as their own blocks
        buf = []
        for l in lines:
            if is_heading(l) or is_list_item(l):
                if buf:
                    out.append(" ".join(buf)); buf = []
                out.append(l.strip())
            elif per_line:
                out.append(l.strip())
            else:
                buf.append(l.strip())
        if buf:
            out.append(" ".join(buf))
    return out


def is_heading(line):
    s = line.strip()
    if s.startswith("#"):
        return True
    words = s.split()
    return 0 < len(words) <= 10 and not re.search(r"[.!?:]$", s) and s[:1].isupper() and not s.endswith(",")


REF_LINE = re.compile(r"^\s*(?:[A-Z][a-z]+(?: [A-Z][a-z]+)?:\s*)?(?:[1-3] )?[A-Z][a-z]{1,9}\.? \d+(?::\d+(?:[-–]\d+)?)?:")


def is_list_item(line):
    """Bullets, numbered items, and reference-gloss lines ("John 1:18: ...") are not running prose."""
    return bool(re.match(r"\s*(?:[-*•]|\d+[.)])\s+", line)) or bool(REF_LINE.match(line))


def prose_paragraphs(text):
    """Paragraphs that are running prose (>= 2 sentences or >= 25 words)."""
    out = []
    for p in paragraphs(text):
        if is_heading(p) or is_list_item(p):
            continue
        if len(words_of(p)) >= 25 or len(sentences(p)) >= 2:
            out.append(p)
    return out


def sentences(text):
    t = re.sub(r"\s+", " ", text.strip())
    if not t:
        return []
    # protect abbreviations and verse refs like "Heb. 1:1"
    t = re.sub(r"\b(" + ABBREV + r")\.", lambda m: m.group(1) + "․", t)
    t = re.sub(r"\b([A-Z])\.(?=\s?[A-Z]\.)", lambda m: m.group(1) + "․", t)  # initials
    parts = re.split(r"(?<=[.!?])[\"')\]]?\s+(?=[\"'(\[]?[A-Z0-9])", t)
    return [p.replace("․", ".").strip() for p in parts if p.strip()]


def words_of(text):
    return re.findall(r"[A-Za-z0-9]+(?:['-][A-Za-z0-9]+)*", text)


def find_phrases(low, phrases):
    hits = []
    for ph in phrases:
        pat = r"(?<![a-z])" + re.escape(ph) + r"(?![a-z])"
        n = len(re.findall(pat, low))
        if n:
            hits.append((ph, n))
    return hits


def snippet(s, n=110):
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


# ---------------------------------------------------------------- detectors

NOT_BUT = [
    r"\b(?:not|n't)\s+(?:just|only|merely|simply)\b[^.!?]{0,90}?\b(?:but|it's|it is|they're|we're|but also)\b",
    r"\b(?:is|was|are|were)(?:n't| not)\s+(?:about|a|an|the)\b[^.;!?]{0,60}?[,;—–-]\s*(?:it's|it is|it was|but|they're|this is)\b",
    r"\bnot because\b[^.;!?]{0,80}\bbut because\b",
    r"\bless (?:about|a|an)\b[^.;!?]{0,50}\b(?:than|and more)\b",
]
SPLIT_NOT = re.compile(r"^(?:it|this|that|they|he|she|the \w+)(?:'s| is| was| are| were)?\s*(?:n't|not)\b|^(?:it|this|that)(?: is| was)n't\b", re.I)
SPLIT_POS = re.compile(r"^(?:it|this|that|they|he|she)(?:'s| is| was| are| were)\b", re.I)
COLON_REVEAL = re.compile(r"^(?:The|Here's|Here is|One|My|Our|And the|But the|What|This)\b[^:.!?]{0,45}:\s+[a-z]")
COPULA = re.compile(r"\b(?:serves?|served|serving|stands?|stood|functions?|acts?|operates?)\s+as\s+(?:a|an|the|both)\b|\bboasts?\b", re.I)
SIGNPOST = re.compile(
    r"\b(?:it(?:'s| is) (?:worth|important|crucial|essential|vital) (?:noting|to note|mentioning|to remember|to understand|to recognize)"
    r"|(?:notably|importantly|interestingly|crucially|essentially|simply put|put simply),"
    r"|in other words,|to put it (?:simply|another way)|the key (?:point|takeaway|insight|lesson|difference|question) (?:is|here)"
    r"|let(?:'s| us) (?:explore|dive|break|take a (?:closer )?look|unpack|examine|consider)"
    r"|as (?:we've|we have|I've|I have) (?:seen|discussed|noted|mentioned)|as mentioned (?:earlier|above|before)"
    r"|in this (?:essay|paper|post|article|section|piece|reflection|letter)"
    r"|this (?:essay|paper|post|article|reflection) (?:will|explores|examines|argues|discusses|aims))\b",
    re.I,
)
QA_PAIR = re.compile(r"(?:^|\s)([A-Z][^.?!]{0,70}\?)\s+([A-Z][^.?!]{0,60}[.!])")
# stance labels: "I'm convinced", "I firmly believe", "my settled view", "my view ... is more provisional"
STANCE = re.compile(
    r"\bI(?:'m| am)\s+(?:(?:fully|completely|absolutely|quite|very|firmly|deeply|thoroughly|now|still|also|just as|equally|every bit as|less|more)\s+)?(?:convinced|persuaded|certain|sure|confident)\b"
    r"|\bI\s+(?:firmly|strongly|truly|deeply|wholeheartedly|fully|confidently)\s+(?:believe|hold|affirm|maintain|reject|agree|think)\b"
    r"|\bI\s+hold\b[^.!?;]{0,40}?\b(?:firmly|strongly|confidently|provisionally|tentatively|loosely)\b"
    r"|\bmy\s+(?:settled|firm|firmest|considered|strong|tentative|provisional|working)\s+(?:view|conviction|position|answer|belief|judgment|conclusion)\b"
    r"|\bmy\s+(?:view|position|answer|belief|conviction)\b[^.!?;]{0,60}?\bis\s+(?:more\s+|less\s+|much\s+)?(?:provisional|tentative|settled|firm|firmer)\b"
    r"|\bI\s+(?:remain|stay|am still)\s+(?:convinced|unconvinced|persuaded|unpersuaded|confident)\b", re.I)
# relative-strength frames that point back at an earlier label: "I'm just as sure", "I am equally firm"
STANCE_REL = re.compile(
    r"\b(?:I|I'm|I am|I've|we|we're|we are)\b[^.!?;]{0,40}?\b(?:just as|equally|every bit as|no less)\s+(?:sure|confident|firm|firmly|certain|convinced|strongly|persuaded|committed)\b"
    r"|\bwith (?:the same|equal)\s+(?:confidence|certainty|conviction|firmness|assurance)\b", re.I)
# paragraph-final summary closers of any length: "So I can trust all of it...", "That's why..."
SUMMARY_OPENER = re.compile(
    r"^(?:So,? (?:I|I'm|we|you|it|it's|this|that|that's|the|in|all|there|my|our)\b|And so\b|(?:That's|That is|This is|Which is) (?:why|how)\b|In the end\b|Ultimately\b"
    r"|In short\b|In sum\b|All (?:of )?this\b|In other words\b|Put simply\b|Simply put\b|At the end of the day\b"
    r"|The (?:point|lesson|upshot|takeaway|bottom line) is\b|(?:This|That) (?:means|shows|proves)\b)", re.I)
# unnamed authorities: "Some theologians argue", "Many people believe", "Studies show"
VAGUE_SOURCE = re.compile(
    r"\b(?<!too )(?<!how )(?:some|many|most|several|certain)\s+(?:theologians|scholars|critics|experts|people|researchers|commentators|historians|observers"
    r"|analysts|writers|thinkers|authors|philosophers|economists|scientists|educators)\s+(?:(?:also|even|still|now|today|often|would|might|may|have|will|do)\s+)?"
    r"(?:argue|argued|say|said|claim|claimed|believe|believed|think|thought|take|took|hold|held|suggest|suggested|contend|contended|maintain|maintained"
    r"|insist|insisted|agree|agreed|assert|asserted|assume|assumed|feel|felt|reject|rejected|object|objected|warn|warned|teach|taught)\b"
    r"|(?:^|(?<=[,;:(] )|\b(?:that|and|but|as|because|since|while|though|although)\s+)(?:experts|studies|research)\s+(?:agree|show|shows|suggest|suggests|have shown|has shown)\b", re.I)
# application or maxim cue in a paragraph's last sentence (outline hint only, not scored)
APPLICATION = re.compile(
    r"\b(?:I|I'm|my|me|we|we're|our|us|you|your)\b[^.!?]*?\b(?:should|ought to|must|need to|have to|want to)\b"
    r"|\b(?:should|ought to|must|need to|have to|want to)\b[^.!?]*?\b(?:I|my|me|we|our|us|you|your)\b", re.I)
ADJ_SUFFIX = re.compile(r"(?:ous|ive|ful|ible|able|ic|ical|ent|ant|est|less|ary|ory|ish)$")
NOMINAL = re.compile(r"\b[a-z]{4,}(?:tion|tions|sion|sions|ment|ments|ness|ity|ities|ance|ence)\b")
CONTRACTION = re.compile(r"\b[A-Za-z]+(?:n't|'re|'ve|'ll|'d|'m)\b|\b(?:it|that|there|here|what|who|he|she|let)'s\b", re.I)
DASH = re.compile(r"—|–|(?<=\w) -- (?=\w)|(?<=\w)--(?=\w)| - (?=[a-z])")
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐✅]")
FUNCTION_WORDS = set("a an the of to and or but in on at by for with from as is are was were be been being it its this that these those i me my we our you your he him his she her they them their not no so if then than too very can will would should could may might must do does did have has had".split())


def noun_rider_re(lex):
    """', evidence of how…', ', a sign that…', ', a testament to…': a trailing noun phrase that asserts significance."""
    return re.compile(r",\s+(?:(?:a|an|one more|yet another|further)\s+)?(?:(?:clear|powerful|striking|vivid|telling|fitting|lasting|living|sure|quiet|small|stark)\s+)?"
                      r"(?:" + "|".join(re.escape(n) for n in lex.get("noun_riders", [])) + r")\s+(?:of|that|to)\b", re.I)


RIDER_SKIP = {"however", "fact", "indeed", "course", "turn", "short", "sum", "addition", "contrast", "effect", "words",
              "is", "was", "are", "were", "be", "been", "became", "becomes", "remains", "remained", "seems", "seemed"}


def has_noun_rider(sent, lex):
    """True when the rider closes a clause ('…wide acceptance, evidence of how…'), not after an opener ('However, evidence…')."""
    for m in noun_rider_re(lex).finditer(sent):
        before = words_of(sent[: m.start()])
        if len(before) >= 4 and before[-1].lower() not in RIDER_SKIP:
            return True
    return False


def ending_tags(sent, lex):
    """Hints for the outline's endings list: summary closer, significance rider, application or maxim."""
    tags = []
    if SUMMARY_OPENER.match(sent):
        tags.append("summary closer")
    if has_noun_rider(sent, lex) or re.search(r",\s+(?:thereby\s+|thus\s+)?(?:" + "|".join(re.escape(r) for r in lex["ing_riders"]) + r")\b", sent, re.I):
        tags.append("rider")
    if APPLICATION.search(sent):
        tags.append("application?")
    return tags


def detect_triads(sent):
    """Count lists of exactly three short items: 'X, Y, and Z'."""
    n3 = nother = 0
    for m in re.finditer(r"((?:[\w'-]+(?: [\w'-]+){0,4}, ){2,})(?:and|or) [\w'-]+", sent):
        items = m.group(1).count(", ") + 1
        if items == 3:
            n3 += 1
        else:
            nother += 1
    return n3, nother


def detect_doublets(sent, adjset):
    out = []
    for m in re.finditer(r"\b(?:(?:most|more|so|both|very)\s+)?([a-z]+)\s+and\s+(?:(?:most|more|so|very)\s+)?([a-z]+)\b", sent):
        a, b = m.group(1), m.group(2)
        if a == b or a in FUNCTION_WORDS or b in FUNCTION_WORDS:
            continue
        ia = a in adjset or (len(a) > 5 and ADJ_SUFFIX.search(a))
        ib = b in adjset or (len(b) > 5 and ADJ_SUFFIX.search(b))
        if ia and ib:
            out.append(m.group(0))
    return out


def alliteration_runs(words):
    """Windows of 4 consecutive content words where >=3 share an initial consonant."""
    content = [w.lower() for w in words if w.lower() not in FUNCTION_WORDS and len(w) > 2 and w[0].isalpha()]
    hits = 0
    i = 0
    while i + 4 <= len(content):
        win = content[i : i + 4]
        initials = Counter(w[0] for w in win if w[0] not in "aeiou")
        if initials and initials.most_common(1)[0][1] >= 3:
            hits += 1
            i += 4
        else:
            i += 1
    return hits


def flat_runs(lengths, tol=0.25, minlen=3):
    """Runs of >= minlen adjacent sentences whose lengths stay within +-tol of the run mean (or 3 words)."""
    runs = []
    start = 0
    for i in range(1, len(lengths) + 1):
        seg = lengths[start:i]
        mean = sum(seg) / len(seg)
        ok = all(abs(x - mean) <= max(3, tol * mean) for x in seg)
        if not ok:
            if i - 1 - start >= minlen:
                runs.append((start, i - 1))
            start = i - 1
    if len(lengths) - start >= minlen:
        runs.append((start, len(lengths)))
    return runs


def guess_genre(text, low):
    if re.search(r"\b(?:said|whispered|asked)\b", low) and low.count('"') >= 6:
        return "fiction"
    if re.search(r"(?:^|\n)\s*(?:dear |hi |hello |hey )|(?:^|\n)\s*(?:sincerely|best regards|regards|best|thanks|cheers),?\s*(?:\n|$)", text.lower()):
        return "professional"
    if re.search(r"\b(?:et al\.|\(\d{4}\)|participants|findings|literature|scripture|theolog|hypothes|survey)\b", low):
        return "academic"
    return "general"


def scan(text, genre="auto", top=8, bands=None, prefs=None, limits=None):
    raw = text
    lex = load_lex()
    inv, oddsp = invisible_chars(text), odd_spaces(text)
    text = normalize(text)
    prose = strip_markup(text)
    low = re.sub(r"\s+", " ", prose.lower())
    words = words_of(prose)
    nw = max(len(words), 1)
    k = 1000.0 / nw
    if genre == "auto":
        genre = guess_genre(text, low)
    genre = GENRE_ALIAS.get(genre, genre)
    wgenre = genre if genre in GENRES else "general"  # genre used for bands and weights

    paras = prose_paragraphs(prose)
    sents = [s for p in paras for s in sentences(p)]
    slen = [len(words_of(s)) for s in sents]
    plens = [len(words_of(p)) for p in paras]
    allb = load_bands() if bands is None else bands
    bands = allb.get(wgenre) or allb.get("fiction" if genre == "fiction" else "expository", {})

    def band(metric, q, default):
        return bands.get(metric, {}).get(q, default)

    def cut(metric, q, default):
        """Threshold for a profile check: the tuned cut when the bands carry one, else percentile q."""
        b = bands.get(metric, {})
        return (b["cut"], b.get("cut_q", "cut")) if "cut" in b else (b.get(q, default), q)

    F = {}  # findings: key -> dict(count, weight, examples, layer, note)

    def add(key, layer, count, weight, examples=None, note=""):
        if count:
            if wgenre in INFO_IN.get(key, ()):
                weight = 0.0
            F[key] = dict(layer=layer, count=count, weight=weight, examples=(examples or [])[:top], note=note)

    # --- hygiene: never scored (not part of the calibrated index)
    if inv:
        F["invisible_characters"] = dict(layer="format", count=sum(inv.values()), weight=0.0,
                                         examples=[f"{n} x{c}" for n, c in inv.most_common()],
                                         note="Hidden characters from copying and pasting. Remove them before submitting: they break search, "
                                              "word counts and some submission systems. Nothing shows they are AI watermarks.")
    # --- residue & stock phrases & vocabulary
    res = find_phrases(low, lex["residue"])
    add("chatbot_residue", "surface", sum(n for _, n in res), 6.0, [p for p, _ in res], "Chat wrapper text left in the piece. Delete.")
    stock = find_phrases(low, lex["stock_phrases"])
    add("stock_phrases", "surface", sum(n for _, n in stock), 2.0, [f"{p} x{n}" if n > 1 else p for p, n in sorted(stock, key=lambda x: -x[1])])
    proper = set()
    for s_ in sentences(prose):
        for w_ in words_of(s_)[1:]:
            if w_[:1].isupper():
                proper.add(w_)
    wa = Counter(w.lower() for w in words if w.lower() in set(lex["words_a"]) and w not in proper)
    add("ai_vocabulary", "surface", sum(wa.values()), 1.5, [f"{w} x{n}" if n > 1 else w for w, n in wa.most_common()])
    wb = Counter(w.lower() for w in words if w.lower() in set(lex["words_b"]))
    if sum(wb.values()) * k > 6:  # only counts as a cluster
        add("common_ai_words_cluster", "surface", sum(wb.values()), 0.5, [f"{w} x{n}" if n > 1 else w for w, n in wb.most_common()], "Weak alone; counts only as a cluster.")
    if genre == "fiction":
        fp = find_phrases(low, lex["fiction_phrases"])
        add("fiction_stock_phrases", "surface", sum(n for _, n in fp), 1.5, [f"{p} x{n}" if n > 1 else p for p, n in sorted(fp, key=lambda x: -x[1])])
        fw = Counter(w.lower() for w in words if w.lower() in set(lex["fiction_words"]))
        add("fiction_ai_vocabulary", "surface", sum(fw.values()), 0.6, [f"{w} x{n}" if n > 1 else w for w, n in fw.most_common()])
    ab = re.findall(r"\b(?:a|the)\s+(?:" + "|".join(lex["abstract_of"]) + r")\s+of\b", low)
    add("abstract_noun_of", "sentence", len(ab), 1.0, [m for m, _ in Counter(ab).most_common()], "'a sense of', 'the weight of': name the concrete thing or cut the wrapper.")

    # --- sentence-level patterns
    nb = []
    for s in sents:
        for pat in NOT_BUT:
            m = re.search(pat, s, re.I)
            if m:
                nb.append(snippet(s)); break
    for a, b in zip(sents, sents[1:]):
        if SPLIT_NOT.search(a) and SPLIT_POS.search(b) and len(words_of(b)) <= 18:
            nb.append(snippet(a + " " + b, 140))
    add("not_x_but_y", "sentence", len(nb), 3.0, nb, "Contrast against a claim nobody made. State the positive point.")

    rather = [snippet(s) for s in sents if re.search(r"\brather than\b|\binstead of\b", s, re.I)]
    if len(rather) * k > 4:
        add("rather_than_cluster", "sentence", len(rather), 0.8, rather, "Weak; legitimate when both halves carry information.")

    riders = []
    rider_re = re.compile(r",\s+(?:thereby\s+|thus\s+)?(?:" + "|".join(re.escape(r) for r in lex["ing_riders"]) + r")\b", re.I)
    for s in sents:
        if rider_re.search(s):
            riders.append(snippet(s))
    add("ing_rider", "sentence", len(riders), 2.5, riders, "Trailing -ing clause that claims significance. Keep the fact, drop the rider.")

    nrid = [snippet(s) for s in sents if has_noun_rider(s, lex)]
    add("noun_rider", "sentence", len(nrid), 1.0, nrid, "', evidence of…', ', a sign that…': the appositive cousin of the -ing rider. End on the evidence, or state the claim plainly in its own clause.")

    if genre != "fiction":
        vague = [snippet(s) for s in sents if VAGUE_SOURCE.search(s)]
        add("vague_attribution", "sentence", len(vague), 1.0, vague, "Unnamed source ('some theologians argue'). Use the name the source gives; otherwise ask the user. Never invent one.")

    cop = [snippet(s) for s in sents if COPULA.search(s)]
    add("copula_avoidance", "sentence", len(cop), 1.5, cop, "'serves as', 'stands as', 'boasts': use is/has.")

    sp = [snippet(s) for s in sents if SIGNPOST.search(s)]
    add("signposting", "sentence", len(sp), 2.0, sp, "Tells the reader what to notice instead of saying it.")

    cr = [snippet(s) for s in sents if COLON_REVEAL.search(s)]
    add("colon_reveal", "sentence", len(cr), 2.0, cr)

    qa = [snippet(m.group(0)) for m in QA_PAIR.finditer(" ".join(sents)) if len(words_of(m.group(1))) <= 12]
    add("self_answered_question", "sentence", len(qa), 2.0, qa)

    hed = []
    hedge_re = re.compile(r"\b(?:" + "|".join(re.escape(h) for h in lex["hedges"]) + r")\b", re.I)
    for s in sents:
        if len(hedge_re.findall(s)) >= 3:
            hed.append(snippet(s))
    add("stacked_hedges", "sentence", len(hed), 1.5, hed)

    t3 = tother = 0
    tri_ex = []
    for s in sents:
        a, b = detect_triads(s)
        t3 += a; tother += b
        if a:
            tri_ex.append(snippet(s))
    tcut, tq = cut("triads_k", "p90", 4.2)
    if t3 >= 2 and t3 * k > tcut:
        add("triad_habit", "sentence", t3, 1.5, tri_ex, f"{t3} three-item lists vs {tother} other-length lists ({t3 * k:.1f}/1k; human {tq} {tcut:.1f}).")

    dbl = []
    adjset = set(lex["adjectives"])
    for s in sents:
        dbl += detect_doublets(s.lower(), adjset)
    if len(dbl) * k > 2.5:
        add("paired_modifiers", "sentence", len(dbl), 1.0, [d for d, _ in Counter(dbl).most_common()], "'free and gracious', 'complete and final'. Keep the one that carries meaning; common in formal human prose too.")

    tr_re = re.compile(r"^(?:" + "|".join(re.escape(t) for t in lex["transitions"]) + r")\b,?", re.I)
    trs = [tr_re.match(s).group(0).rstrip(",") for s in sents if tr_re.match(s)]
    if sents and len(trs) / len(sents) > 0.18 and len(trs) >= 3:
        add("connective_openers", "sentence", len(trs), 1.0, [f"{w} x{n}" if n > 1 else w for w, n in Counter(t.lower() for t in trs).most_common()], f"{len(trs)}/{len(sents)} sentences open with a stock connective.")

    mor = find_phrases(low, lex["moral_cues"])
    add("moralizing_cues", "structure", sum(n for _, n in mor), 1.0, [f"{p} x{n}" if n > 1 else p for p, n in mor], "Thematic commentary / lesson statements (StoryScope: AI 76% vs human 51%).")

    # dashes
    nd = len(DASH.findall(prose))
    dcut, dq = cut("dash_k", "p50", band("semi_paren_dash_k", "p50", 7.0))
    if nd and nd * k > dcut and nd * k > 3.0:
        add("dash_density", "surface", nd, 0.8, [f"{nd * k:.1f} per 1,000 words (human {dq} {dcut:.1f})"], "Weak alone, and only in clusters. Never strip every dash: a text with no dashes, semicolons, or parentheses is its own tell.")

    # fragments in a row
    frag = []
    for a, b in zip(sents, sents[1:]):
        if len(words_of(a)) <= 4 and len(words_of(b)) <= 4 and not re.search(r"\d", a + b):
            frag.append(snippet(a + " " + b))
    add("dramatic_fragments", "sentence", len(frag), 0.4 if genre == "fiction" else 1.0, frag)

    # --- rhythm
    rhythm = {}
    if len(slen) >= 6:
        mean = statistics.mean(slen)
        sd = statistics.pstdev(slen)
        cv = sd / mean if mean else 0
        runs = flat_runs(slen)
        in_runs = sum(e - s for s, e in runs)
        rhythm = dict(sentences=len(slen), mean=round(mean, 1), sd=round(sd, 1), cv=round(cv, 2),
                      short_share=round(sum(x <= 8 for x in slen) / len(slen), 2),
                      long_share=round(sum(x >= 30 for x in slen) / len(slen), 2),
                      flat_run_share=round(in_runs / len(slen), 2), longest_flat_run=max([e - s for s, e in runs] or [0]))
        if cv < 0.30 and len(slen) >= 8:
            add("flat_sentence_rhythm", "rhythm", 1, 1.5, [f"length CV {cv:.2f} (human median ~0.49)"], "Sentence lengths are very even.")
        if in_runs / len(slen) > 0.5 and len(slen) >= 8:
            ex = [snippet(" | ".join(str(slen[i]) for i in range(s, e)), 60) for s, e in runs[:3]]
            add("same_length_runs", "rhythm", len(runs), 1.0, ex, f"{in_runs}/{len(slen)} sentences sit in runs of similar length.")
        smax = max(slen)
        ccut, cq = cut("sent_max", "p10", 35)
        if len(slen) >= 12 and smax < ccut:
            add("sentence_ceiling", "rhythm", 1, 2.5 if genre != "fiction" else 1.0, [f"longest sentence {smax} words (human {cq} {ccut:.0f} in ~450 words)"],
                "No long, loose sentences. Join two related sentences in a few places; don't chain whole paragraphs.")
        # floor: short-sentence share below the human low cut
        nshort = sum(x <= 8 for x in slen)
        floor, fq = cut("short8", "p10", 0.206 if genre == "fiction" else 0.03)
        if len(slen) >= 20 and nshort / len(slen) < floor:
            add("sentence_floor", "rhythm", 1, 1.0, [f"{nshort} of {len(slen)} sentences ({nshort / len(slen):.0%}) are 8 words or fewer (human {fq} {floor:.0%})"],
                "No short sentences. Let one or two points stand alone in a plain short sentence; don't chop whole paragraphs.")
        long35 = sum(x >= 35 for x in slen) / len(slen)
        ocut, oq = cut("long35", "p90", 0.375)
        if len(slen) >= 10 and long35 > ocut + (0.05 if "cut" not in bands.get("long35", {}) else 0):
            add("over_chained", "rhythm", 1, 1.5, [f"{long35:.0%} of sentences are 35+ words (human {oq} {ocut:.0%})"],
                "Over-correction: too many long chained sentences. Split where a sentence carries two points.")

    # openers / templated frames (line-start labels like "Statement:" are format, not prose)
    sents = [re.sub(r"^(?:[A-Z][\w'-]*(?: [\w'-]+){0,2}):\s+", "", x) for x in sents]
    if len(sents) >= 8:
        first = Counter(words_of(s)[0].lower() for s in sents if words_of(s))
        w, n = first.most_common(1)[0]
        if n / len(sents) > 0.3 and w not in ("the",):
            add("repeated_opener", "sentence", n, 1.0, [f"'{w}' opens {n}/{len(sents)} sentences"])
        tri = Counter(" ".join(words_of(s)[:3]).lower() for s in sents if len(words_of(s)) >= 3)
        frames = [(f, n) for f, n in tri.items() if n >= 3]
        mid = Counter()
        stance = Counter()
        for s in sents:
            toks = words_of(s)
            for i in range(1, len(toks) - 2):
                tri3 = toks[i : i + 3]
                if any(x[:1].isupper() and x != "I" for x in tri3):
                    continue
                mid[" ".join(tri3).lower()] += 1
            for i in range(len(toks) - 1):
                if toks[i][:1].isupper() or toks[i + 1][:1].isupper():
                    continue
                a_, b_ = toks[i].lower(), toks[i + 1].lower()
                if (a_.endswith("ly") or b_.endswith("ly")) and not ({a_, b_} & FUNCTION_WORDS) and len(a_) > 2 and len(b_) > 2:
                    stance[a_ + " " + b_] += 1
        seen = {f for f, _ in frames}
        frames += [(f, n) for f, n in mid.items() if n >= 4 and f not in seen and not set(f.split()) <= FUNCTION_WORDS]
        frames += [(f, n) for f, n in stance.items() if n >= 3 and not any(f in g for g, _ in frames)]
        if frames:
            add("templated_frames", "structure", sum(n for _, n in frames), 0.5, [f"'{f}' x{n}" for f, n in sorted(frames, key=lambda x: -x[1])], "Same sentence frame recycled. Check whether the venue requires it before changing.")

    # stance labels cycled across sections ("I'm convinced", "my settled view", "I'm just as sure")
    lab = []
    nrel = 0
    for s in sents:
        rel = STANCE_REL.search(s)
        m = rel or STANCE.search(s)
        if m:
            nrel += bool(rel)
            lab.append(f"{m.group(0)}" + ("  (relative)" if rel else "") + f"  <- {snippet(s, 70)}")
    if nrel >= 2 or len(lab) >= 3:
        add("stance_labels", "structure", len(lab), 1.0, lab,
            f"{len(lab)} stance labels, {nrel} relative ('just as sure', 'equally firm'). Use a relative label at most once and carry strength in the claim itself.")

    # paragraph shape
    pstats = {}
    plens = [len(words_of(p)) for p in paras]
    if len(plens) >= 4:
        pm = statistics.mean(plens)
        pcv = statistics.pstdev(plens) / pm if pm else 0
        pstats = dict(paragraphs=len(plens), mean_words=round(pm), cv=round(pcv, 2))
        if pcv < 0.25:
            add("uniform_paragraphs", "structure", 1, 0.5, [f"paragraph length CV {pcv:.2f}"], "Every paragraph about the same size.")
    kick = []
    mor_re = re.compile(r"\b(?:matter|matters|mattered|truly|real|lesson|reminder|remind|means|meaning|everything|nothing|always|never|power|beauty|why|what it|that's|this is|and that|which is|all the difference)\b", re.I)
    for p in paras:
        ss = sentences(p)
        if len(ss) >= 3:
            last = ss[-1]
            if len(words_of(last)) <= 14 and mor_re.search(last):
                kick.append(snippet(last))
    if kick:
        add("paragraph_kickers", "structure", len(kick), 1.0, kick, "Short closing line that restates or moralizes. End on the last concrete point.")
    closers = []
    for p in paras:
        ss = sentences(p)
        if len(ss) >= 2 and SUMMARY_OPENER.match(ss[-1]) and snippet(ss[-1]) not in kick:
            closers.append(snippet(ss[-1]))
    add("summary_closer", "structure", len(closers), 1.0, closers, "The paragraph ends on 'So…', 'That's why…', 'Ultimately…'. A long kicker is still a kicker. End on the last concrete point.")
    if paras:
        lastp = paras[-1].lower()
        if re.match(r"(?:in conclusion|in summary|to sum up|ultimately|overall|in the end|at the end of the day|as (?:i|we) (?:look|move) (?:forward|ahead)|looking ahead|moving forward)", lastp):
            add("recap_ending", "structure", 1, 2.5, [snippet(paras[-1])])

    # profile checks against human bands (Brown corpus, ~450-word samples)
    body_colons = 0
    for line in prose.split("\n"):
        q = re.sub(r"\b\d+:\d+(?:[-\u2013]\d+)?:?", "", line)          # verse/time refs and the label colon after them
        q = re.sub(r"^\s*(?:[A-Z][\w'.-]*(?: [\w'.-]+){0,3}):", "", q)  # line-start labels ("Statement:", "Key Scripture:")
        q = re.sub(r"^\s*(?:[1-3] )?[A-Z][a-z]{1,9}\.? \d+:", "", q)
        body_colons += q.count(":")
    colon_k = body_colons * k
    kcut, kq = cut("colon_k", "p90", 4.4)
    if body_colons >= 2 and colon_k > kcut:
        add("colon_heavy", "sentence", body_colons, 1.5, [f"{colon_k:.1f} colons per 1k words in running prose (human {kq} {kcut:.1f})"], "Colons used to stage reveals or set up lists.")
    spd = prose.count(";") + prose.count("(") + nd
    if genre != "fiction" and nw >= 300 and spd == 0:
        add("narrow_punctuation", "sentence", 1, 1.0, ["no semicolons, parentheses, or dashes"], "Human prose (median ~8.5/1k) mixes these in; use them where they fit, never by quota.")
    if len(plens) >= 5:
        pm_ = statistics.mean(plens)
        pcv_ = statistics.pstdev(plens) / pm_ if pm_ else 0
        if pm_ < cut("para_mean", "p25", 60)[0] and pcv_ < 0.4 and genre != "fiction":
            add("short_even_paragraphs", "structure", 1, 1.0, [f"mean paragraph {pm_:.0f} words, CV {pcv_:.2f}"], "Many short, similar paragraphs.")
    lasts = [len(words_of(sentences(p)[-1])) for p in paras if len(sentences(p)) >= 3]
    if len(lasts) >= 4 and statistics.mean(lasts) < cut("last_sent_mean", "p25", 19)[0]:
        add("short_paragraph_endings", "structure", len(lasts), 1.0, [f"paragraphs end on {statistics.mean(lasts):.0f}-word sentences on average (human median {band('last_sent_mean', 'p50', 24):.0f})"], "Paragraphs close on a short line.")
    ttr = len({w.lower() for w in words[:300]}) / max(1, min(300, nw))
    vcut, vq = cut("ttr300", "p90", 0.633)
    if nw >= 300 and ttr > vcut:
        add("high_word_variety", "surface", 1, 0.8, [f"type/token over first 300 words {ttr:.2f} (human {vq} {vcut:.2f})"], "Possible synonym cycling: repeat the right word instead of rotating near-synonyms.")
    ingk = sum(w.lower().endswith("ing") and len(w) > 5 for w in words) * k
    icut, iq = cut("ing_k", "p90", 36)
    if ingk > icut:
        add("ing_heavy", "sentence", 1, 0.8, [f"{ingk:.0f} -ing words per 1k (human {iq} {icut:.0f})"])

    # formatting
    md_bold = len(re.findall(r"\*\*[^*]+\*\*", text))
    bold_labels = len(re.findall(r"^\s*(?:[-*•]|\d+[.)])\s+\*\*[^*]+:?\*\*:?", text, re.M))
    emojis = len(EMOJI.findall(text))
    title_heads = [l.strip() for l in text.split("\n") if l.strip().startswith("#") and len(l.split()) >= 4
                   and sum(w[:1].isupper() for w in l.lstrip("# ").split() if len(w) > 3) >= 0.8 * max(1, len([w for w in l.lstrip("# ").split() if len(w) > 3]))]
    add("bold_label_lists", "format", bold_labels, 1.5, [], "Every bullet has a bold label and colon.")
    if md_bold * k > 8 and not bold_labels:
        add("decorative_bold", "format", md_bold, 0.8)
    add("emoji", "format", emojis, 1.5)
    add("title_case_headings", "format", len(title_heads), 0.5, title_heads)

    allit = alliteration_runs(words)
    if allit * k > 8:
        add("alliteration", "sentence", allit, 1.0, [], "Sound-patterned phrasing (StoryScope: alliteration prominent in 98% of AI vs 79% of human stories).")

    # --- informational metrics (no score)
    info = dict(words=len(words), genre=genre,
                contractions_per_1k=round(len(CONTRACTION.findall(prose)) * k, 1),
                nominalizations_per_100=round(len(NOMINAL.findall(low)) * 100 / nw, 1),
                dashes_per_1k=round(nd * k, 1),
                triads=t3, other_lists=tother,
                rhythm=rhythm, paragraphs=pstats,
                odd_spaces=dict(oddsp),
                # the measures the human bands describe (data/human_bands.json)
                profile=dict(sent_max=max(slen) if slen else None,
                             long35=round(sum(x >= 35 for x in slen) / len(slen), 3) if slen else None,
                             short8=round(sum(x <= 8 for x in slen) / len(slen), 3) if slen else None,
                             para_mean=round(statistics.mean(plens), 1) if plens else None,
                             colon_k=round(colon_k, 2), semi_paren_dash_k=round(spd * k, 2), dash_k=round(nd * k, 2),
                             ing_k=round(ingk, 2), ttr300=round(ttr, 3) if nw >= 300 else None, triads_k=round(t3 * k, 2),
                             last_sent_mean=round(statistics.mean(lasts), 1) if lasts else None))

    # --- index: density-weighted for countable tells, flat weight for habit/profile flags
    FLAT = {"flat_sentence_rhythm", "sentence_ceiling", "uniform_paragraphs", "recap_ending", "narrow_punctuation", "short_even_paragraphs",
            "short_paragraph_endings", "high_word_variety", "ing_heavy", "colon_heavy", "triad_habit", "templated_frames", "repeated_opener",
            "common_ai_words_cluster", "connective_openers", "rather_than_cluster", "dash_density", "title_case_headings"}
    score = 0.0
    for key, f in F.items():
        if key in FLAT:
            score += f["weight"] * (1.0 if f["count"] <= 1 else min(2.0, math.log2(1 + f["count"]) / 1.6))
        else:
            score += f["weight"] * min(f["count"] * k, 12.0)
    label = next(lbl for lim, lbl in BANDS if score < lim)
    banned = set(prefs.get("ban", ())) if prefs else set()
    if banned & {"semicolon", "dash", "parenthesis"} and "narrow_punctuation" in F:
        F["narrow_punctuation"]["note"] = f"Expected: your preferences ban {', '.join(sorted(banned))}. Ignore."
    if "dash" in banned and "dash_density" in F:
        F["dash_density"]["note"] = "Your preferences ban dashes: remove them all (see PREFS)."
    return dict(index=round(score, 2), band=label, info=info, findings=F,
                prefs=dict(sources=prefs.get("sources", []), ban=sorted(prefs.get("ban", ())),
                           violations=check_prefs(raw, prefs)) if prefs else None,
                limits=check_limits(raw, limits, prefs))



# ---------------------------------------------------------------- preferences and hard limits

PREF_PATHS = [os.path.join(HERE, "..", "preferences.md"),
              os.path.join(os.path.expanduser("~"), ".claude", "slop-no-more", "preferences.md"),
              os.path.join(os.path.expanduser("~"), ".config", "slop-no-more", "preferences.md")]
if os.environ.get("SLOP_NO_MORE_PREFS"):
    PREF_PATHS.append(os.path.expanduser(os.environ["SLOP_NO_MORE_PREFS"]))
BANNABLE = ("semicolon", "dash", "colon", "parenthesis", "exclamation")
BAN_ALIASES = dict(zip(
    ("semicolons", "dashes", "colons", "parentheses", "exclamations"), BANNABLE
))
BAN_ALIASES.update({name: name for name in BANNABLE})
WORDS_PER_PAGE = 275  # 12 pt Times New Roman, double-spaced, 1-inch margins (MLA/APA student papers)


def load_prefs(paths=None):
    """Front matter of each preferences file that exists, later files overriding earlier ones.
    Blank values inherit. 'default' resets a setting. Notes are guidance for the writer."""
    defaults = dict(ban=set(), max_sentence_words=None, words_per_page=WORDS_PER_PAGE,
                    contractions=None, colon_labels=set())
    prefs = dict(defaults, sources=[])
    for path in PREF_PATHS if paths is None else paths:
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except FileNotFoundError:
            continue
        m = re.match(r"\s*---\n(.*?)\n---", text, re.S)
        if not m:
            continue
        found = False
        for number, line in enumerate(m.group(1).splitlines(), 2):
            line = line.split("#", 1)[0]
            if ":" not in line:
                continue
            key, val = (x.strip() for x in line.split(":", 1))
            if key not in defaults:
                raise ValueError(f"{path}:{number}: unknown preference {key!r}")
            if not val:
                continue
            found = True
            if val.lower() == "default" or (val.lower() == "none" and key == "ban"):
                prefs[key] = defaults[key]
            elif key == "ban":
                bans = [part.strip().lower() for part in val.split(",")]
                if any(mark not in BAN_ALIASES for mark in bans):
                    raise ValueError(f"{path}:{number}: invalid punctuation ban: {val!r}")
                prefs["ban"] = {BAN_ALIASES[mark] for mark in bans}
            elif key == "colon_labels":
                prefs[key] = {label.strip().casefold() for label in val.split(",") if label.strip()}
            elif key in ("max_sentence_words", "words_per_page") and re.fullmatch(r"[1-9][0-9]*", val):
                prefs[key] = int(val)
            elif key == "contractions" and val.lower() in ("yes", "no"):
                prefs["contractions"] = val.lower()
            else:
                raise ValueError(f"{path}:{number}: invalid value for {key}: {val!r}")
        if found:
            prefs["sources"].append(os.path.normpath(path))
    return prefs


CITATION_NAME = r"[A-Z][\w.'’-]*"
CITATION_AUTHOR = (
    rf"(?:[1-3] )?{CITATION_NAME}"
    rf"(?: (?:and |& )?{CITATION_NAME}|, (?:and |& )?{CITATION_NAME}| et al\.)*"
)
CITATION_NUMBER = r"(?:p{1,2}\.\s*)?\d+(?::\d+)?(?:[-–]\d+)?"
CITATION_PART = rf"(?:{CITATION_AUTHOR},?\s+)?{CITATION_NUMBER}(?:,\s*{CITATION_NUMBER})?"
CITATION_GROUP = re.compile(r"\((?:" + CITATION_PART + r")(?:\s*;\s*(?:" + CITATION_PART + r"))*\)")
COLON_LABELS = {"statement", "discussion", "position", "key scripture", "subject", "to", "from", "cc", "date"}


def _mask_allowed(text):
    """Blank out spans where banned punctuation is legitimate: quotations, block quotes, citations in
    parentheses, URLs and code, number ranges (1-3, 4:6-11), times and verse references (John 3:16)."""
    def blank(m):
        return " " * len(m.group(0))
    t = re.sub(r'"[^"\n]{1,800}"', blank, text)
    t = re.sub(r"(?m)^\s*>.*$", blank, t)
    t = re.sub(r"https?://[^\s<>]*[^\s<>.,!?;:)]|`[^`]+`", blank, t)
    t = CITATION_GROUP.sub(blank, t)
    t = re.sub(r"\d\s*[-\u2013]\s*\d", blank, t)              # ranges
    t = re.sub(r"\d:\d", blank, t)                             # 3:16, 10:30
    return t


def editable_sentences(text):
    """Sentence stream for constraint checks, including short paragraphs and list items."""
    for block in paragraphs(text):
        if not is_heading(block):
            yield from sentences(re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", block))


BAN_PATTERNS = {
    "semicolon": r";",
    "dash": r"\u2014|\u2013|(?<=\w) -{1,2} (?=\w)|(?<=\w)--(?=\w)",
    "colon": r"(?<!^)(?<=[A-Za-z\)\]'\"]):(?=\s)",
    "parenthesis": r"\(",
    "exclamation": r"!",
}


def check_prefs(text, prefs):
    """Banned punctuation in running text (headings and labels like "Key Scripture:" included only for
    semicolons and dashes; colons after a heading-style label at line start are allowed), and sentences
    over max_sentence_words. Returns {rule: dict(count, examples)}."""
    out = {}
    if not prefs:
        return out
    t = normalize(text)
    masked = _mask_allowed(t)
    for rule in sorted(prefs.get("ban", ())):
        pat = re.compile(BAN_PATTERNS[rule], re.M)
        hits = list(pat.finditer(masked))
        if rule == "colon":  # a short label at line start ("Statement: ...") is a format convention
            labels = COLON_LABELS | prefs.get("colon_labels", set())

            def is_label(h):
                head = t[t.rfind("\n", 0, h.start()) + 1:h.start()].lstrip()
                return head.startswith("#") or head.strip(" *-").casefold() in labels
            hits = [h for h in hits if not is_label(h)]
        if hits:
            ex = []
            for h in hits[:6]:
                a, b = max(0, h.start() - 50), min(len(t), h.end() + 40)
                ex.append(("..." if a else "") + t[a:b].replace("\n", " ").strip() + ("..." if b < len(t) else ""))
            out[rule] = dict(count=len(hits), examples=ex)
    if prefs.get("contractions") == "no":
        hits = list(CONTRACTION.finditer(masked))
        if hits:
            out["contractions"] = dict(count=len(hits), examples=[t[max(0, h.start() - 40):h.end() + 30].replace("\n", " ").strip() for h in hits[:6]])
    cap = prefs.get("max_sentence_words")
    if cap:
        longs = [x for x in editable_sentences(strip_markup(t)) if len(words_of(x)) > cap]
        if longs:
            out["max_sentence_words"] = dict(count=len(longs), examples=[f"[{len(words_of(x))}] {snippet(x, 100)}" for x in longs[:6]])
    return out


def parse_range(spec, metric=None):
    """A bare number sets a maximum, =N is exact, and N-M sets both bounds."""
    if spec is None:
        return None
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:[-\u2013]|to)\s*(\d+(?:\.\d+)?)\s*", str(spec))
    if m:
        lo, hi = map(float, m.groups())
    else:
        m = re.fullmatch(r"\s*(=)?\s*(\d+(?:\.\d+)?)\s*", str(spec))
        if not m:
            raise ValueError(f"not a number or range: {spec!r}")
        hi = float(m.group(2))
        lo = hi if m.group(1) else None
    bounds = [value for value in (lo, hi) if value is not None]
    if not all(math.isfinite(value) for value in bounds) or (lo is not None and lo > hi):
        raise ValueError(f"invalid range: {spec!r}")
    if metric in ("words", "sentences") and not all(value.is_integer() for value in bounds):
        raise ValueError(f"{metric} require whole-number counts")
    return lo, hi


def count_words(text):
    """Word count the way Word counts it: whitespace-separated tokens, Markdown markers dropped."""
    t = re.sub(r"(?m)^\s*(?:#+|[-*\u2022]|>)\s+", "", normalize(text))
    t = re.sub(r"\*\*|__|`", "", t)
    return len([w for w in t.split() if re.search(r"\w", w)])


def check_limits(text, limits, prefs=None):
    """limits: dict with any of words, pages, sentences -> (min|None, max). Pages are an estimate."""
    if not limits:
        return None
    wpp = (prefs or {}).get("words_per_page") or WORDS_PER_PAGE
    nw = count_words(text)
    t = normalize(text)
    ns = sum(1 for _ in editable_sentences(t))
    vals = dict(words=nw, sentences=ns, pages=nw / wpp)
    rows = []
    for key in ("words", "pages", "sentences"):
        if key not in limits or limits[key] is None:
            continue
        lo, hi = limits[key]
        v = vals[key]
        status = "OVER" if v > hi else "UNDER" if lo is not None and v < lo else "ok"
        rows.append(dict(limit=key, value=v, min=lo, max=hi, status=status,
                         over_by_words=math.ceil(nw - hi * (wpp if key == "pages" else 1)) if status == "OVER" and key != "sentences" else None))
    return dict(words=nw, sentences=ns, pages_est=round(vals["pages"], 2), words_per_page=wpp, checks=rows)


# ---------------------------------------------------------------- diff (meaning lock)

STARTERS = set("""the a an this that these those it its in on at as if when while because since though although but and or so
yet for nor some many most each every all no not what how why where who which there here he she they we i you my our your his her
their one two three first second third finally also even then now today however therefore thus still such after before during until
both either neither more less other another any much few several only just perhaps maybe yes let do does did is are was were be
can could should would will may might must""".split())


def lock_items(text):
    """Items that must survive a rewrite: refs, numbers, quotes, non-ASCII terms, names, URLs/code."""
    t = normalize(text)
    items = set()
    for m in re.finditer(r"\b(?:[1-3]\s)?[A-Z][a-z]{1,9}\.?\s\d{1,3}(?::\d{1,3}(?:[-\u2013]\d{1,3})?)?(?:[-\u2013]\d{1,3})?\b", t):
        items.add(("ref", re.sub(r"\s+", " ", m.group(0).replace("\u2013", "-"))))
    body = re.sub(r"(?m)^\s*(?:[-*\u2022]\s+)?(?:\d+[.)]|[A-Za-z][.)])\s+", "", t)  # list markers
    body = re.sub(r"\*\*|__", "", body)
    for m in re.finditer(r"\b\d[\d,.:%/-]*\b", body):
        items.add(("num", m.group(0).rstrip(".,")))
    for m in re.finditer(r'"([^"]{3,120})"', t):
        items.add(("quote", m.group(1)))
    for m in re.finditer(r"\b[a-z]*[\u00c0-\u024f\u0370-\u03ff][\w\u00c0-\u024f\u0370-\u03ff]*\b", t):
        items.add(("term", m.group(0)))
    chunks = []
    for line in body.split("\n"):
        line = re.sub(r"^\s*(?:[-*\u2022>#]+\s*)+", "", line)
        chunks += sentences(line)
    mid_caps = set()
    for s in chunks:
        for w in re.findall(r"[A-Za-z][\w-]*", s)[1:]:
            if w[0].isupper():
                mid_caps.add(w)
    for s in chunks:
        ws = re.findall(r"[A-Za-z][\w-]*", s)
        for i, w in enumerate(ws):
            if not w[0].isupper() or w.lower() in STARTERS or len(w) < 2:
                continue
            if i == 0:
                # sentence-initial: a name only if it is capitalized mid-sentence elsewhere,
                # possessive, or followed by another capitalized word ("Festal Letter")
                nxt = ws[1] if len(ws) > 1 else ""
                if not (w in mid_caps or re.match(re.escape(w) + r"'s\b", s) or (nxt[:1].isupper() and nxt.lower() not in STARTERS)):
                    continue
            items.add(("name", w))
    for m in re.finditer(r"https?://\S+|[\w.+-]+@[\w-]+\.[\w.]+|`[^`]+`", t):
        items.add(("code", m.group(0)))
    return items


def _present(item, text):
    kind, val = item
    if kind == "name":
        return re.search(r"\b" + re.escape(val) + r"\b", text) is not None
    if kind == "num":
        return re.search(r"(?<![\d])" + re.escape(val) + r"(?![\d])", text) is not None
    return re.sub(r"\s+", " ", val) in re.sub(r"\s+", " ", text)


QUANTITY = re.compile(
    r"(?<![\w-])(?P<value>[+\-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)"
        r"(?:[ \t]*(?P<unit>%|(?:percent|mg|kg|g|µg|mcg|mL|L|mm|cm|km|m|Hz|kHz|MHz|GB|MB|ms)\b))?"
)
QUANTITY_RECIPIENT = re.compile(r"^[ \t]*(?:[a-z][a-z-]*[ \t]+){0,3}(?:to|for)[ \t]+([A-Z][\w'-]*)\b")
CLAIM_CUES = {
    "condition": re.compile(r"\b(?:if|unless|provided that|as long as)\b", re.I),
    "uncertainty": re.compile(r"\b(?:may|might|could|possibly|perhaps|suggests?)\b", re.I),
    "negation": re.compile(r"\b(?:not|never|cannot)\b|n['’]t\b", re.I),
}


def quantity_changes(before, after):
    """Compare signed values and common units, with advisory recipient comparisons."""
    def collect(text):
        values, recipients = Counter(), {}
        for match in QUANTITY.finditer(text):
            value = match["value"].replace("−", "-").lstrip("+").replace(",", "")
            unit = match["unit"] or ""
            if unit == "percent":
                unit = "%"
            quantity = value + (" " + unit if unit and unit != "%" else unit)
            values[quantity] += 1
            recipient = QUANTITY_RECIPIENT.match(text[match.end():])
            if recipient:
                recipients.setdefault(recipient[1], Counter())[quantity] += 1
        return values, recipients

    original, original_context = collect(before)
    revised, revised_context = collect(after)
    changes = [
        dict(quantity=value, before=original[value], after=revised[value])
        for value in sorted(original.keys() | revised.keys())
        if original[value] != revised[value]
    ]
    contexts = [
        dict(recipient=name, before=dict(original_context[name]), after=dict(revised_context[name]))
        for name in sorted(original_context.keys() & revised_context.keys())
        if original_context[name] != revised_context[name]
    ]
    return changes, contexts


RUN_MIN = 8
RUN_TOKEN = re.compile(r"\u2016|[A-Za-z0-9\u00c0-\u024f]+(?:['-][A-Za-z0-9]+)*")


def run_tokens(text, exclude_quotes=True):
    t = normalize(text)
    if exclude_quotes:
        t = re.sub(r'"[^"\n]{3,600}"', " \u2016 ", t)       # quotes become a barrier token
        t = re.sub(r"(?m)^\s*>.*$", " \u2016 ", t)            # block quotes
    return [None if token == "\u2016" else token for token in RUN_TOKEN.findall(t)]


def shared_spans(source, draft, n):
    """Find draft spans backed by uninterrupted matches at a single source location."""
    a, b = ([token.lower() if token is not None else None for token in words]
            for words in (source, draft))
    positions = {}
    for i in range(len(a) - n + 1):
        gram = tuple(a[i:i + n])
        if None not in gram:
            positions.setdefault(gram, []).append(i)
    furthest = 0
    for i in range(len(b) - n + 1):
        best = i
        for j in positions.get(tuple(b[i:i + n]), ()):
            if i and j and b[i - 1] is not None and b[i - 1] == a[j - 1]:
                continue  # this match extends one that starts earlier
            length = n
            while i + length < len(b) and j + length < len(a):
                token = b[i + length]
                if token is None or token != a[j + length]:
                    break
                length += 1
            best = max(best, i + length)
        if best > i and best > furthest:
            yield i, best
            furthest = best


def verbatim_runs(orig, new, n=RUN_MIN):
    """Runs of n+ consecutive words shared with the original, outside quotations."""
    a, b = run_tokens(orig), run_tokens(new)
    spans = sorted(shared_spans(a, b, n), key=lambda span: span[0] - span[1])
    return [" ".join(b[start:end]) for start, end in spans]


def parse_terms(spec):
    """'a, b; c' or a path to a file with one term per line (or comma-separated)."""
    if not spec:
        return []
    if os.path.isfile(spec):
        spec = read(spec)
    return [t.strip() for t in re.split(r"[,;\n]", spec) if t.strip()]


def diff(orig, new, genre="auto", protect=None, prefs=None, limits=None):
    to, tn = normalize(orig), normalize(new)
    quantities, quantity_contexts = quantity_changes(to, tn)
    claim_hints = []
    original_sentences = list(editable_sentences(to))
    for cue, pattern in CLAIM_CUES.items():
        if not pattern.search(tn):
            example = next((s for s in original_sentences if pattern.search(s)), None)
            if example:
                claim_hints.append(dict(cue=cue, before=snippet(example)))
    missing = sorted(f"{k}:{v}" for k, v in lock_items(orig) if not _present((k, v), tn))
    prot = []
    for term in protect or []:
        term_n = normalize(term)
        pat = re.compile(r"(?<!\w)" + re.escape(term_n) + r"(?!\w)")
        c0, c1 = len(pat.findall(to)), len(pat.findall(tn))
        prot.append(dict(term=term_n, before=c0, after=c1))
    missing += [f"protected:{p['term']}" for p in prot if p["before"] and not p["after"]]
    added = sorted(f"{k}:{v}" for k, v in lock_items(new) if not _present((k, v), to))
    wa, wb = words_of(normalize(orig)), words_of(normalize(new))
    ca = {w.lower() for w in wa if w.lower() not in FUNCTION_WORDS}
    cb = {w.lower() for w in wb if w.lower() not in FUNCTION_WORDS}
    s0 = scan(orig, genre=genre)
    s1 = scan(new, genre=s0["info"]["genre"])
    f0 = {k: v["count"] for k, v in s0["findings"].items()}
    f1 = {k: v["count"] for k, v in s1["findings"].items()}

    def shape(t):
        t = normalize(t)
        return dict(paragraphs=len([p for p in re.split(r"\n\s*\n", t) if p.strip()]),
                    list_items=len(re.findall(r"(?m)^\s*(?:[-*\u2022]|\d+[.)])\s+", t)),
                    questions=t.count("?"))
    sh0, sh1 = shape(orig), shape(new)

    def bigrams(x):
        w = [t.lower() for t in words_of(x)]
        return set(zip(w, w[1:]))
    s_orig = [x for p in prose_paragraphs(normalize(orig)) for x in sentences(p) if len(words_of(x)) >= 6]
    s_new = [bigrams(x) for p in prose_paragraphs(normalize(new)) for x in sentences(p)]
    kept = 0
    for x in s_orig:
        b0 = bigrams(x)
        if b0 and any(len(b0 & b1) / len(b0) >= 0.7 for b1 in s_new):
            kept += 1
    retained = dict(kept=kept, total=len(s_orig))
    runs = verbatim_runs(orig, new)
    return dict(
        retained=retained,
        verbatim_runs=dict(min_words=RUN_MIN, count=len(runs), words=sum(len(r.split()) for r in runs), runs=runs),
        protected=prot,
        invisible_before=dict(invisible_chars(orig)), invisible_after=dict(invisible_chars(new)),
        prefs=dict(sources=prefs.get("sources", []), ban=sorted(prefs.get("ban", ())),
                   before={k: v["count"] for k, v in check_prefs(orig, prefs).items()},
                   violations=check_prefs(new, prefs)) if prefs else None,
        limits=check_limits(new, limits, prefs),
        structure=dict(before=sh0, after=sh1),
        length=dict(before=len(wa), after=len(wb), change_pct=round(100.0 * (len(wb) - len(wa)) / max(1, len(wa)), 1)),
        content_word_overlap=round(len(ca & cb) / max(1, len(ca | cb)), 2),
        missing_locked=missing, new_locked=added,
        quantity_changes=quantities, quantity_context_changes=quantity_contexts,
        claim_review=dict(status="not_assessed", hints=claim_hints),
        genre=s0["info"]["genre"],
        index=dict(before=s0["index"], after=s1["index"], band_before=s0["band"], band_after=s1["band"]),
        findings_before=f0, findings_after=f1,
        rising=[dict(finding=k, before=f0.get(k, 0), after=f1[k], info=s1["findings"][k]["weight"] == 0)
                for k in sorted(f1) if f1[k] > f0.get(k, 0)],
        rhythm_before=s0["info"]["rhythm"], rhythm_after=s1["info"]["rhythm"],
    )



# ---------------------------------------------------------------- overlap with sources

def overlap(paper, sources, n=RUN_MIN):
    """Runs of n+ unquoted paper words shared with each source, including source quotations.
    sources: list of (name, text). Returns per-source runs and the share of the paper's words they cover."""
    b = run_tokens(paper)
    covered = set()
    out = []
    for name, text in sources:
        spans = sorted(shared_spans(run_tokens(text, exclude_quotes=False), b, n),
                       key=lambda span: span[0] - span[1])
        source_covered = {i for start, end in spans for i in range(start, end)}
        covered.update(source_covered)
        runs = [" ".join(b[start:end]) for start, end in spans]
        out.append(dict(source=name, count=len(runs), words=len(source_covered), runs=runs))
    nwords = len([w for w in b if w])
    return dict(min_words=n, paper_words=nwords, covered_words=len(covered),
                covered_pct=round(100.0 * len(covered) / max(1, nwords), 1), sources=out)


def print_overlap(o):
    print(f"OVERLAP  runs of {o['min_words']}+ words shared with the sources, quotations excluded")
    print(f"  {o['covered_words']} of the paper's {o['paper_words']} words outside quotations ({o['covered_pct']}%) sit inside a shared run")
    for src in o["sources"]:
        print(f"\n  {src['source']}: {src['count']} run{'s' if src['count'] != 1 else ''}, {src['words']} words")
        for r in src["runs"][:12]:
            print(f"    = {snippet(r, 150)}  [{len(r.split())}]")
        if src["count"] > 12:
            print(f"    ... {src['count'] - 12} more (--json for all)")
    if any(src["count"] for src in o["sources"]):
        print("\n  Review matches in context for quotations, attribution, or required wording.")


# ---------------------------------------------------------------- voice profile

LONG_WORD = re.compile(r"\b[A-Za-z]{10,}\b")
FIRST_PERSON = re.compile(r"\b(?:I|me|my|mine|myself|I'm|I've|I'd|I'll)\b")


def voice_profile(text):
    """Measures of how someone writes, for comparing a writing sample with a draft."""
    t = normalize(text)
    prose = strip_markup(t)
    words = words_of(prose)
    nw = max(len(words), 1)
    k = 1000.0 / nw
    paras = prose_paragraphs(prose) or [prose]
    slen = [len(words_of(x)) for p in paras for x in sentences(p)]
    slen = [length for length in slen if length]
    ns = len(slen)
    masked = _mask_allowed(prose)
    srt = sorted(slen)
    pct = lambda q: srt[min(ns - 1, int(q * ns))] if ns else 0
    return dict(
        words=len(words), sentences=ns,
        sent_mean=round(statistics.mean(slen), 1) if ns else 0,
        sent_p10=pct(0.10), sent_p90=pct(0.90), sent_max=max(slen, default=0),
        short8=round(sum(x <= 8 for x in slen) / max(ns, 1), 2),
        long30=round(sum(x >= 30 for x in slen) / max(ns, 1), 2),
        para_mean=round(statistics.mean(len(words_of(p)) for p in paras), 1),
        contractions_k=round(len(CONTRACTION.findall(prose)) * k, 1),
        first_person_k=round(len(FIRST_PERSON.findall(prose)) * k, 1),
        long_words_pct=round(100.0 * len(LONG_WORD.findall(prose)) / nw, 1),
        word_len=round(statistics.mean(len(w) for w in words), 2) if words else 0,
        nominal_100=round(len(NOMINAL.findall(prose.lower())) * 100.0 / nw, 1),
        semicolon_k=round(len(re.findall(BAN_PATTERNS["semicolon"], masked)) * k, 1),
        dash_k=round(len(re.findall(BAN_PATTERNS["dash"], masked)) * k, 1),
        colon_k=round(len(re.findall(BAN_PATTERNS["colon"], masked)) * k, 1),
        paren_k=round(len(re.findall(r"\(", masked)) * k, 1),
        question_k=round(prose.count("?") * k, 1),
    )


# metric: (label, absolute floor for a gap to count, hint when the draft is higher, hint when lower)
PROFILE_METRICS = {
    "sent_mean": ("average sentence length (words)", 3.0, "shorter sentences on average", "longer sentences on average"),
    "sent_p10": ("short end of sentence length (10th pct)", 2.0, "a few shorter sentences", "fewer very short sentences"),
    "sent_p90": ("long end of sentence length (90th pct)", 4.0, "fewer long sentences", "a few longer sentences"),
    "para_mean": ("average paragraph length (words)", 25.0, "shorter paragraphs", "longer paragraphs"),
    "contractions_k": ("contractions per 1,000 words", 4.0, "fewer contractions", "more contractions"),
    "first_person_k": ("I / me / my per 1,000 words", 8.0, "less first person", "more first person"),
    "long_words_pct": ("long words (10+ letters), % of words", 1.5, "plainer, shorter words", "fewer plain words, more precise terms"),
    "nominal_100": ("-tion/-ment/-ness nouns per 100 words", 1.0, "verbs instead of -tion nouns", "more noun phrases"),
    "semicolon_k": ("semicolons per 1,000 words", 1.5, "fewer semicolons", "a semicolon where you'd use one"),
    "dash_k": ("dashes per 1,000 words", 1.5, "fewer dashes", "a dash where you'd use one"),
    "colon_k": ("colons per 1,000 words", 1.5, "fewer colons", "a colon where you'd use one"),
    "paren_k": ("parentheses per 1,000 words", 1.5, "fewer parentheses", "a parenthetical where you'd use one"),
    "question_k": ("questions per 1,000 words", 2.0, "fewer questions", "a question where you'd ask one"),
}


def compare_profiles(sample, draft):
    """Gaps where the draft sits well outside the sample: |d - s| > max(35% of s, the metric's floor)."""
    ps, pd = voice_profile(sample), voice_profile(draft)
    gaps = []
    if ps["words"] and pd["words"]:
        for key, (label, floor, hi, lo) in PROFILE_METRICS.items():
            sv, dv = ps[key], pd[key]
            tol = max(0.35 * abs(sv), floor)
            if abs(dv - sv) > tol:
                gaps.append(dict(metric=key, label=label, sample=sv, draft=dv, score=round(abs(dv - sv) / tol, 2),
                                 hint=hi if dv > sv else lo))
    gaps.sort(key=lambda g: -g["score"])
    return dict(sample=ps, draft=pd, gaps=gaps, sample_too_short=ps["words"] < 300)


def print_profile(c):
    s, d = c["sample"], c["draft"]
    print(f"VOICE PROFILE  sample {s['words']} words / draft {d['words']} words")
    if not s["words"] or not d["words"]:
        print("  The sample and draft both need words for a comparison.")
        return
    if c["sample_too_short"]:
        print("  ! the sample is under 300 words: treat every gap below as a rough hint")
    print(f"  {'':42s} {'sample':>8s} {'draft':>8s}")
    for key, (label, *_rest) in PROFILE_METRICS.items():
        mark = "!" if any(g["metric"] == key for g in c["gaps"]) else " "
        print(f"  {mark} {label:40s} {s[key]:>8g} {d[key]:>8g}")
    if c["gaps"]:
        print("\n  Biggest gaps (the draft vs how you write), largest first:")
        for g in c["gaps"][:6]:
            print(f"    - {g['label']}: {g['draft']:g} vs your {g['sample']:g}. Aim for {g['hint']}.")
        print("  These are habits to lean toward, not quotas. Preferences and the assignment come first.")
    else:
        print("\n  No large gaps: the draft sits within your range on every measure.")


# ---------------------------------------------------------------- output

def print_prefs_limits(pr, lim, label="TEXT"):
    if pr is not None:
        src = ", ".join(pr["sources"]) or "none found"
        print(f"PREFS   from {src}" + (f"   ban: {', '.join(pr['ban'])}" if pr["ban"] else ""))
        for rule, v in pr["violations"].items():
            print(f"  ! {label} breaks preference '{rule}' x{v['count']}" + (" (fix before returning)" if label == "REWRITE" else ""))
            for ex in v["examples"]:
                print(f"      - {ex}")
        if pr["sources"] and not pr["violations"]:
            print(f"  no machine-checked preference violations in the {label.lower()}")
    if lim:
        print(f"LIMITS  {lim['words']} words, {lim['sentences']} sentences, about {lim['pages_est']} pages"
              f" (at {lim['words_per_page']} words/page: 12 pt, double-spaced; confirm in Word)")
        for c in lim["checks"]:
            if c["min"] == c["max"]:
                rng = f"exactly {c['max']:g}"
            else:
                rng = (f"{c['min']:g}-" if c["min"] is not None else "max ") + f"{c['max']:g}"
            extra = f", cut about {c['over_by_words']} words" if c.get("over_by_words") else ""
            print(f"  {'!' if c['status'] != 'ok' else ' '} {c['limit']:9s} {c['value']:g} vs {rng}: {c['status']}{extra}")


def print_scan(r):
    i = r["info"]
    print(f"SLOPSCAN  index {r['index']}  ({r['band']})   words {i['words']}  genre {i['genre']}")
    rh = i.get("rhythm") or {}
    if rh:
        print(f"  rhythm: {rh['sentences']} sentences, mean {rh['mean']} words, CV {rh['cv']}, short<=8 {rh['short_share']:.0%}, long>=30 {rh['long_share']:.0%}, in flat runs {rh['flat_run_share']:.0%}")
    print(f"  per 1k words: contractions {i['contractions_per_1k']}, dashes {i['dashes_per_1k']}; nominalizations/100w {i['nominalizations_per_100']}; lists of three {i['triads']} vs other {i['other_lists']}")
    print_prefs_limits(r.get("prefs"), r.get("limits"))
    if not r["findings"]:
        print("  no findings")
        return
    order = {"structure": 0, "rhythm": 1, "sentence": 2, "surface": 3, "format": 4}
    for key, f in sorted(r["findings"].items(), key=lambda kv: (kv[1]["weight"] == 0, order[kv[1]["layer"]], -kv[1]["weight"] * kv[1]["count"])):
        tag = "info" if f["weight"] == 0 else f["layer"]
        print(f"\n  [{tag}] {key}  x{f['count']}" + (f"  - {f['note']}" if f["note"] else ""))
        for ex in f["examples"]:
            print(f"      - {ex}")


def print_diff(d):
    print_prefs_limits(d.get("prefs"), d.get("limits"), "REWRITE")
    L = d["length"]
    print(f"LENGTH  {L['before']} -> {L['after']} words ({L['change_pct']:+}%)   content-word overlap {d['content_word_overlap']}")
    print(f"INDEX   {d['index']['before']} ({d['index']['band_before']}) -> {d['index']['after']} ({d['index']['band_after']})")
    rb, ra = d["rhythm_before"], d["rhythm_after"]
    if rb and ra:
        print(f"RHYTHM  CV {rb['cv']} -> {ra['cv']}   flat-run share {rb['flat_run_share']} -> {ra['flat_run_share']}")
    rt = d["retained"]
    if rt["total"]:
        print(f"RETAINED {rt['kept']}/{rt['total']} prose sentences kept near-verbatim ({100 * rt['kept'] // rt['total']}%)")
    vr = d["verbatim_runs"]
    if vr["count"]:
        print(f"VERBATIM {vr['count']} run{'s' if vr['count'] != 1 else ''} of {vr['min_words']}+ words carried over from the original ({vr['words']} words; quotes excluded)")
        for r in vr["runs"][:8]:
            print(f"    = {snippet(r, 140)}  [{len(r.split())}]")
        if vr["count"] > 8:
            print(f"    ... {vr['count'] - 8} more (--json for all)")
    ib, ia = d["invisible_before"], d["invisible_after"]
    if ib or ia:
        print(f"INVISIBLE characters {sum(ib.values())} -> {sum(ia.values())}" + (f"  (still present: {', '.join(f'{k} x{v}' for k, v in ia.items())})" if ia else ""))
    print("LITERAL CHECKS")
    if d["missing_locked"]:
        print("  MISSING from rewrite (verify nothing was lost):")
        for x in d["missing_locked"]:
            print("    - " + x)
    else:
        print("  no missing literal items flagged")
    for p in d["protected"]:
        if not p["before"]:
            print(f"  protected term not found in the original: {p['term']}")
        elif 0 < p["after"] < p["before"]:
            print(f"  protected {p['term']}: {p['before']} -> {p['after']} occurrences")
    if d["new_locked"]:
        print("  NEW in rewrite (verify each is supported by the source or the user):")
        for x in d["new_locked"]:
            print("    + " + x)
    for change in d["quantity_changes"]:
        print(f"  QUANTITY {change['quantity']}: {change['before']} -> {change['after']} occurrences")
    for change in d["quantity_context_changes"]:
        print(f"  CHECK QUANTITY FOR {change['recipient']}: {change['before']} -> {change['after']}")
    print("CLAIM REVIEW  not assessed by this command")
    for hint in d["claim_review"]["hints"]:
        print(f"  check whether the {hint['cue']} still holds: {hint['before']}")
    sb, sa = d["structure"]["before"], d["structure"]["after"]
    print(f"SHAPE   paragraphs {sb['paragraphs']} -> {sa['paragraphs']}   list items {sb['list_items']} -> {sa['list_items']}   questions {sb['questions']} -> {sa['questions']}")
    if sa["list_items"] < sb["list_items"]:
        print("  ! list items were removed or folded into prose: keep real lists unless the list itself was the tell")
    if sa["questions"] < sb["questions"]:
        print("  ! a question was dropped: closing questions and calls to action are content")
    if sb["paragraphs"] >= 3 and abs(sa["paragraphs"] - sb["paragraphs"]) > max(1, sb["paragraphs"] // 4):
        print("  ! paragraph count changed a lot: keep the author's paragraphing unless a break was the tell")
    keys = sorted(set(d["findings_before"]) | set(d["findings_after"]))
    if keys:
        print("FINDINGS  before -> after")
        for k in keys:
            print(f"  {k:28s} {d['findings_before'].get(k, 0):>3} -> {d['findings_after'].get(k, 0)}")
    for r in d["rising"]:
        print(f"  ! RISING {r['finding']} {r['before']} -> {r['after']}" + (" (info)" if r["info"] else "")
              + ": the rewrite made this worse. Fix it, or say in the notes why it stays.")


TIME_PHRASE_RE = re.compile(
    r"\b(?:before|after|by|until|till|from|through)\s+(?:the\s+)?"
    r"(?:\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?"
    r"|monday|tuesday|wednesday|thursday|friday|saturday|sunday"
    r"|january|february|march|april|may|june|july|august|september|october|november|december"
    r"|\d{1,2}\s+(?:january|february|march|april|may|june|july|august|september|october|november|december))",
    re.I)
QUOTE_RE = re.compile(r'"([^"]{3,})"|“([^”]{3,})”')


def auto_protect(text):
    """Literal phrases a rewrite must not change without saying so: time bounds and quotations."""
    found = []
    for m in TIME_PHRASE_RE.finditer(text):
        found.append(m.group(0))
    for m in QUOTE_RE.finditer(text):
        found.append(m.group(1) or m.group(2))
    seen, out = set(), []
    for x in found:
        key = x.lower()
        if key not in seen:
            seen.add(key)
            out.append(x)
    return out


def verify(orig, new, genre="auto", mode="auto", protect=None, prefs=None, limits=None):
    """One gate for a finished edit. Auto-protects time bounds and quotations, then checks
    literals, structure, length, preferences, limits, and under- or over-editing for the mode."""
    prot = list(protect or []) + auto_protect(orig)
    d = diff(orig, new, genre=genre, protect=prot, prefs=prefs, limits=limits)
    blockers, warnings = [], []
    for item in d.get("missing_locked", []):
        tokens = re.findall(r"\d+|[A-Z][a-z]+", item)
        if re.search(r"\d", item) and tokens and all(t in new for t in tokens):
            continue
        blockers.append("missing " + item)
    for item in d.get("new_locked", []):
        if item.startswith(("name:", "num:")):
            blockers.append("new " + item)
    for q in d.get("quantity_changes", []):
        if q["after"] < q["before"]:
            blockers.append(f"lost quantity {q['quantity']}: {q['before']} -> {q['after']}")
        elif q["after"] > q["before"]:
            blockers.append(f"duplicated quantity {q['quantity']}: {q['before']} -> {q['after']}")
    for q in d.get("quantity_context_changes", []):
        blockers.append(f"quantity changed for {q['recipient']}")
    if d["structure"]["after"]["list_items"] < d["structure"]["before"]["list_items"]:
        blockers.append("list items were removed or folded into prose")
    if d.get("prefs") and d["prefs"].get("violations"):
        blockers.extend("preference: " + x for x in d["prefs"]["violations"])
    if d.get("limits"):
        for c in d["limits"].get("checks", []):
            if c["status"] != "ok":
                blockers.append(f"{c['limit']} {c['value']} is {c['status']} ({c['min']}-{c['max']})")
    if not (d.get("limits") and d["limits"].get("checks")):
        if d["length"]["before"] >= 60 and abs(d["length"]["change_pct"]) > 25:
            blockers.append(f"length {d['length']['change_pct']:+}% is outside 25%")
    words = len(orig.split())
    rt = d["retained"]
    ratio = rt["kept"] / rt["total"] if rt["total"] else None
    if mode == "rewrite" and words >= 80 and ratio is not None and ratio > 0.85:
        blockers.append(f"under-edit: {100 * ratio:.0f}% of sentences kept, but the request was a rewrite")
    if mode in ("polish", "own") and words >= 80 and ratio is not None:
        cap = 0.6 if mode == "own" else 0.5
        if ratio < cap:
            blockers.append(f"over-edit: only {100 * ratio:.0f}% of sentences kept in {mode} mode")
    return {"mode": mode, "blockers": blockers, "warnings": warnings,
            "retained": rt, "length": d["length"], "auto_protected": auto_protect(orig), "detail": d}


def print_verify(v):
    rt, L = v["retained"], v["length"]
    ratio = f"{100 * rt['kept'] // rt['total']}% kept" if rt["total"] else "no prose sentences"
    print(f"VERIFY  v{skill_version()}  mode={v['mode']}  {ratio}  length {L['change_pct']:+}%")
    if v["auto_protected"]:
        print("AUTO-PROTECTED  " + "; ".join(v["auto_protected"][:10]))
    if v["blockers"]:
        print("BLOCKERS")
        for b in v["blockers"]:
            print("  - " + b)
        print("Fix these and rerun verify. Do not return the text while verify exits nonzero.")
    else:
        print("PASS  no blockers")


def doctor(check=False):
    import platform
    print("slop-no-more " + skill_version())
    print("python " + platform.python_version())
    print("skill dir " + os.path.normpath(os.path.join(HERE, "..")))
    print("preferences " + (", ".join(os.path.normpath(p) for p in PREF_PATHS) or "none"))
    if not check:
        return
    try:
        from urllib.request import Request, urlopen
        req = Request("https://api.github.com/repos/G0Osey99/slop-no-more/releases/latest",
                      headers={"User-Agent": "slop-no-more-doctor"})
        with urlopen(req, timeout=6) as stream:
            latest = json.load(stream).get("tag_name", "").lstrip("v")
        state = "up to date" if latest == skill_version() else "update available"
        print("latest release " + (latest or "unknown") + " (" + state + ")")
    except Exception as exc:  # network or rate limit: report, never fail the edit
        print("latest release unknown (" + str(exc)[:70] + ")")


def skill_version():
    try:
        with open(os.path.join(HERE, "..", "SKILL.md"), encoding="utf-8") as fh:
            m = re.search(r'^\s+version:\s*"?([\w.-]+)"?', fh.read(), re.M)
        return m.group(1) if m else "unknown"
    except OSError:
        return "unknown"


def outline(text):
    """First and last sentence of every prose paragraph, with hint tags on the last."""
    lex = load_lex()
    out = []
    for p in prose_paragraphs(normalize(text)):
        ss = sentences(p) or [p]
        out.append(dict(first=ss[0], last=ss[-1], sentences=len(ss), tags=ending_tags(ss[-1], lex)))
    return out


def print_outline(rows):
    print("OPENINGS  (outline test: if these read as a clean, evenly paced summary, the structure is machine-shaped)")
    for i, r in enumerate(rows, 1):
        print(f"{i:>2}. {snippet(r['first'], 160)}")
    print("\nENDINGS  (last sentence of each paragraph: sections should not all close on a lesson, maxim, or application)")
    for i, r in enumerate(rows, 1):
        print(f"{i:>2}. {snippet(r['last'], 160)}" + (f"   [{', '.join(r['tags'])}]" if r["tags"] else ""))
    n = sum(bool(r["tags"]) for r in rows)
    if n:
        print(f"\n  {n} of {len(rows)} endings carry a summary, rider, or application cue (hints, not verdicts).")


def read(path):
    if path == "-":
        return sys.stdin.read()
    if path.lower().endswith(".docx"):
        return read_docx(path)
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def read_docx(path):
    """Plain text of a Word file's body, one paragraph per line, blank line between paragraphs (stdlib only)."""
    import zipfile
    import xml.etree.ElementTree as ET
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    paras = []
    for para in root.iter(W + "p"):
        bits = []
        for node in para.iter():
            if node.tag == W + "t" and node.text:
                bits.append(node.text)
            elif node.tag == W + "tab":
                bits.append("\t")
            elif node.tag in (W + "br", W + "cr"):
                bits.append("\n")
        text = "".join(bits).strip()
        if text:
            paras.append(text)
    return "\n\n".join(paras)


def print_pref_files(paths, prefs):
    """Show each preferences file that exists, then the rules the scanner will enforce.
    A missing file is reported, never an error, so this is the safe way to read preferences."""
    for path in paths:
        path = os.path.normpath(os.path.expanduser(path))
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            print("(no file at %s)" % path)
            continue
        print("=== %s ===" % path)
        print(text.rstrip() + "\n")
    if prefs is None:
        print("IN FORCE  none (--no-prefs)")
        return
    print("IN FORCE  ban: %s   max_sentence_words: %s   contractions: %s   words_per_page: %s   extra colon labels: %s" % (
        ", ".join(sorted(prefs["ban"])) or "none", prefs["max_sentence_words"] or "none",
        prefs["contractions"] or "genre default", prefs["words_per_page"],
        ", ".join(sorted(prefs["colon_labels"])) or "none"))


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = {"prefs": 0, "version": 0, "doctor": 0, "scan": 1, "diff": 2, "verify": 2,
                "overlap": 2, "profile": 2, "outline": 1}
    parser.add_argument("command", choices=commands)
    parser.add_argument("files", nargs="*")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--genre", default="auto", choices=("auto", *GENRES, *GENRE_ALIAS))
    parser.add_argument("--top", type=int, default=8)
    parser.add_argument("--protect")
    parser.add_argument("--prefs", action="append", default=[])
    parser.add_argument("--no-prefs", action="store_true")
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--max-change", type=float, default=None,
                        help="with --strict, fail when the length changes by more than this percent")
    parser.add_argument("--words")
    parser.add_argument("--pages")
    parser.add_argument("--sentences")
    parser.add_argument("--min", type=int, default=RUN_MIN)
    parser.add_argument("--mode", default="auto", choices=("auto", "rewrite", "polish", "own"))
    parser.add_argument("--check", action="store_true", help="with doctor, compare with the latest GitHub release")
    if len(argv) < 2:
        parser.print_help()
        return 0
    opts = parser.parse_intermixed_args(argv[1:])
    cmd, args = opts.command, opts.files
    if len(args) < commands[cmd] or (cmd != "overlap" and len(args) != commands[cmd]):
        parser.error(f"{cmd} requires {'at least ' if cmd == 'overlap' else ''}{commands[cmd]} file argument(s)")
    if cmd == "version":
        print("slop-no-more " + skill_version())
        return 0
    if cmd == "doctor":
        doctor(opts.check)
        return 0
    if opts.strict and cmd not in ("scan", "diff"):
        parser.error("--strict requires scan or diff")
    if opts.min < 1 or opts.top < 0:
        parser.error("--min must be positive and --top must be nonnegative")
    paths = [] if opts.no_prefs else list(PREF_PATHS)
    if os.environ.get("SLOP_NO_MORE_BUNDLED_PREFS") == "1":
        paths = paths[:1]
    overrides = [os.path.expanduser(path) for path in opts.prefs]
    paths.extend(overrides)
    try:
        if any(not os.path.isfile(path) for path in overrides):
            raise ValueError("--prefs requires an existing file")
        prefs = load_prefs(paths) if paths else None
        limits = {key: parse_range(getattr(opts, key), key)
                  for key in ("words", "pages", "sentences") if getattr(opts, key) is not None} or None
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if cmd == "prefs":
        print_pref_files(paths, prefs)
        return 0
    if cmd == "scan":
        result = scan(read(args[0]), genre=opts.genre, top=opts.top, prefs=prefs, limits=limits)
        printer = print_scan
    elif cmd == "diff":
        result = diff(read(args[0]), read(args[1]), genre=opts.genre,
                      protect=parse_terms(opts.protect), prefs=prefs, limits=limits)
        printer = print_diff
    elif cmd == "verify":
        result = verify(read(args[0]), read(args[1]), genre=opts.genre, mode=opts.mode,
                        protect=parse_terms(opts.protect), prefs=prefs, limits=limits)
        printer = print_verify
    elif cmd == "overlap":
        result = overlap(read(args[0]), [(os.path.basename(x), read(x)) for x in args[1:]], opts.min)
        printer = print_overlap
    elif cmd == "profile":
        result = compare_profiles(read(args[0]), read(args[1]))
        printer = print_profile
    else:
        result = outline(read(args[0]))
        printer = print_outline
    if opts.json:
        print(json.dumps(result, indent=1))
    else:
        printer(result)
    if cmd == "verify":
        return 1 if result["blockers"] else 0
    if not isinstance(result, dict):
        return 0
    length = result.get("length") or {}
    limit_rows = (result.get("limits") or {}).get("checks", [])
    drift_cap = opts.max_change if opts.max_change is not None else 20.0
    length_drift = (
        not limit_rows
        and length.get("before", 0) >= 60
        and abs(length.get("change_pct", 0)) > drift_cap
    )
    structure = result.get("structure") or {}
    lists_dropped = (structure.get("after", {}).get("list_items", 0)
                     < structure.get("before", {}).get("list_items", 0))
    literal_fail = (
        result.get("missing_locked")
        or result.get("quantity_changes")
        or result.get("quantity_context_changes")
        or [x for x in result.get("new_locked", []) if not x.startswith("quote:")]
        or lists_dropped
    )
    if opts.strict and (
        (result["prefs"] or {}).get("violations")
        or any(check["status"] != "ok" for check in (result["limits"] or {}).get("checks", []))
        or any(not term["after"] for term in result.get("protected", []))
        or literal_fail
        or length_drift
    ):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
