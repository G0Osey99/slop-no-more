"""Run: python3 -m unittest discover -s tests   (from the skill directory)"""
import os, re, sys, unittest
from pathlib import Path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import slopscan as S

SLOP = """In today's fast-paced world, it's important to note that collaboration plays a crucial role in success.
It's not just a tool; it's a testament to our unwavering commitment to excellence.

Additionally, the platform seamlessly integrates with your workflow, highlighting the importance of innovation.
The result? Productivity, creativity, and growth. That's the real lesson.

In conclusion, the future looks bright. I hope this helps!"""

PLAIN = """We moved the standup to Tuesdays because half the team was out on Mondays, and the Monday meetings kept
turning into a recap of the weekend's pager alerts, which nobody needed twice. Dana will send the agenda the night before.
If you can't make it, put your update in the doc; I read it before lunch."""


class ScanTests(unittest.TestCase):
    def test_slop_scores_high(self):
        r = S.scan(SLOP)
        self.assertGreater(r["index"], 16)
        for key in ("chatbot_residue", "stock_phrases", "not_x_but_y", "ing_rider", "self_answered_question", "ai_vocabulary"):
            self.assertIn(key, r["findings"], key)

    def test_scan_with_prefs_survives_many_sentences(self):
        text = " ".join(f"Sentence number {i} has a few ordinary words in it." for i in range(1, 10))
        prefs = dict(ban={"semicolon"}, max_sentence_words=None, words_per_page=275,
                     contractions=None, colon_labels=set(), sources=["test"])
        result = S.scan(text, prefs=prefs)
        self.assertIn("findings", result)
        self.assertIsNotNone(result["prefs"])

    def test_plain_scores_low(self):
        r = S.scan(PLAIN)
        self.assertLess(r["index"], 5)

    def test_proper_noun_not_vocab(self):
        r = S.scan("The Old Testament and the New Testament were read together. " * 3)
        self.assertNotIn("ai_vocabulary", r["findings"])

    def test_label_and_verse_colons_ignored(self):
        t = "Key Scripture: Heb. 1:1-2: God has spoken.\nJohn 1:18: Christ makes the Father known.\n" * 6
        self.assertNotIn("colon_heavy", S.scan(t)["findings"])


class GenreTests(unittest.TestCase):
    def test_aliases(self):
        self.assertEqual(S.scan(PLAIN, genre="email")["info"]["genre"], "professional")
        self.assertEqual(S.scan(PLAIN, genre="essay")["info"]["genre"], "general")
        self.assertEqual(S.scan(PLAIN, genre="post")["info"]["genre"], "casual")

    def test_info_gating_is_per_genre(self):
        saved = S.INFO_IN
        try:
            S.INFO_IN = {"not_x_but_y": {"academic"}}
            self.assertEqual(S.scan(SLOP, genre="academic")["findings"]["not_x_but_y"]["weight"], 0.0)
            self.assertGreater(S.scan(SLOP, genre="general")["findings"]["not_x_but_y"]["weight"], 0.0)
        finally:
            S.INFO_IN = saved

    def test_tuned_cut_overrides_percentile(self):
        t = "We met at noon: the plan changed. Then: a new list. Later: more notes. The end came: quietly. " * 4
        never = {"general": {"colon_k": {"p90": 0.0, "cut": 1000.0, "cut_q": "p95"}}}
        always = {"general": {"colon_k": {"p90": 1000.0, "cut": 0.0, "cut_q": "p75"}}}
        self.assertNotIn("colon_heavy", S.scan(t, genre="general", bands=never)["findings"])
        self.assertIn("colon_heavy", S.scan(t, genre="general", bands=always)["findings"])

    def test_profile_reported(self):
        prof = S.scan(PLAIN)["info"]["profile"]
        for key in ("sent_max", "short8", "colon_k", "triads_k", "ing_k"):
            self.assertIn(key, prof)


class DiffTests(unittest.TestCase):
    ORIG = "Athanasius's Festal Letter 39 (AD 367) confirmed the list. John 17:17: God's word is truth. Paul wrote \"the sun rose\" in kanōn."

    def test_identical_has_no_missing(self):
        d = S.diff(self.ORIG, self.ORIG)
        self.assertEqual(d["missing_locked"], [])
        self.assertEqual(d["new_locked"], [])

    def test_detects_lost_ref_name_and_invention(self):
        new = "Athanasios's Festal Letter 39 (AD 367) confirmed the list in 2019. God's word is truth. Paul wrote \"the sun rose\" in kanōn."
        d = S.diff(self.ORIG, new)
        self.assertIn("ref:John 17:17", d["missing_locked"])
        self.assertIn("name:Athanasius", d["missing_locked"])
        self.assertIn("num:2019", d["new_locked"])

    def test_flags_name_correction(self):
        d = S.diff("Dali and Shultz argued about the frame.", "Dalí and Schulz argued about the frame.")
        self.assertTrue(any(x.startswith("name:") for x in d["missing_locked"]))
        self.assertTrue(any(x.startswith("name:") for x in d["new_locked"]))

    def test_protected_time_preposition_is_locked(self):
        d = S.diff("Send the IDs before Friday.", "Send the IDs by Friday.", protect=["before Friday"])
        self.assertIn("protected:before Friday", d["missing_locked"])

    def test_sentence_position_does_not_matter(self):
        new = "The list was confirmed by Athanasius's Festal Letter 39 (AD 367). God's word is truth (John 17:17). In kanōn Paul wrote \"the sun rose\"."
        self.assertEqual(S.diff(self.ORIG, new)["missing_locked"], [])

    def test_rising_findings_are_listed(self):
        before = "We moved the standup to Tuesday. Dana sends the agenda."
        after = before + " The plan is clear, concise, and complete. The notes are short, sharp, and simple. The room is quiet, cold, and clean."
        rising = {r["finding"]: (r["before"], r["after"]) for r in S.diff(before, after)["rising"]}
        self.assertIn("triad_habit", rising)
        self.assertEqual(rising["triad_habit"][0], 0)
        self.assertEqual(S.diff(before, before)["rising"], [])

    def test_literal_quantities_preserve_units_signs_and_repetitions(self):
        before = "The trial used −5 mg, then 5%, then 5 percent."
        after = "The trial used 5mg, then 5 percent."
        result = S.diff(before, after)
        changes = {row["quantity"]: (row["before"], row["after"]) for row in result["quantity_changes"]}
        self.assertEqual(changes, {"-5 mg": (1, 0), "5 mg": (0, 1), "5%": (2, 1)})
        self.assertEqual(S.diff("It fell by 5%.", "It fell by 5 percent.")["quantity_changes"], [])

    def test_swapped_quantities_are_flagged_at_the_recipient(self):
        before = "The team assigned 5 cases to Dana and 8 cases to Lee."
        after = "The team assigned 8 cases to Dana and 5 cases to Lee."
        result = S.diff(before, after)
        self.assertEqual(result["quantity_changes"], [])
        self.assertEqual(result["quantity_context_changes"], [
            dict(recipient="Dana", before={"5": 1}, after={"8": 1}),
            dict(recipient="Lee", before={"8": 1}, after={"5": 1}),
        ])

    def test_claim_hints_do_not_stand_in_for_claim_review(self):
        result = S.diff("The pilot may help adults if they complete both sessions.", "The pilot helps adults.")
        self.assertEqual(result["claim_review"]["status"], "not_assessed")
        self.assertEqual({hint["cue"] for hint in result["claim_review"]["hints"]}, {"condition", "uncertainty"})
        clean = S.diff("Alice approved the plan.", "The plan was approved.")
        self.assertEqual(clean["claim_review"]["status"], "not_assessed")

    def test_auto_genre_is_fixed_from_original(self):
        before, after = "Dear team,\n\nPlease bring your badge.", "Please bring your badge."
        result = S.diff(before, after)
        self.assertEqual(result["genre"], "professional")
        self.assertEqual(result, S.diff(before, after, genre="professional"))


HERE = os.path.dirname(__file__)
# Synthetic position paper (academic, Position / Discussion) with the patterns the v1.4 checks look for:
# cycled stance labels with one relative label, no short sentences, a noun rider, a summary closer,
# two unnamed sources, and application endings. Its Discussion puts one paragraph per line, as Word exports do.
FIXTURE = os.path.join(HERE, "fixtures", "parking_position_synthetic.txt")
# The real v1.3 rewrite that prompted the v1.4 checks. Kept out of the dist zip; its tests skip when it's absent.
LOCAL = os.path.join(HERE, "local", "doctrinal_rewrite_v1_3.txt")


class V14Fixture:
    """Checks a text the v1.4 checks must fire on. Subclasses set the path and the expected details."""
    PATH = RELATIVE = RIDER = CLOSER = APPLICATION = ""
    PARAS, PARA_AT, TAGS = 0, (0, ""), {}

    @classmethod
    def setUpClass(cls):
        with open(cls.PATH, encoding="utf-8") as fh:
            cls.text = fh.read()
        cls.findings = S.scan(cls.text, genre="academic")["findings"]

    def test_fixture_fires_new_checks(self):
        for key in ("stance_labels", "sentence_floor", "noun_rider", "summary_closer", "vague_attribution"):
            self.assertIn(key, self.findings, key)

    def test_fixture_details(self):
        self.assertTrue(any("(relative)" in e and self.RELATIVE in e for e in self.findings["stance_labels"]["examples"]))
        self.assertTrue(any(self.RIDER in e for e in self.findings["noun_rider"]["examples"]))
        self.assertTrue(any(e.startswith(self.CLOSER) for e in self.findings["summary_closer"]["examples"]))
        self.assertEqual(self.findings["vague_attribution"]["count"], 2)

    def test_word_export_paragraphs_split_per_line(self):
        # the Discussion blocks put one paragraph per line with no blank line between them
        paras = S.prose_paragraphs(S.normalize(self.text))
        self.assertEqual(len(paras), self.PARAS)
        self.assertTrue(paras[self.PARA_AT[0]].startswith(self.PARA_AT[1]))

    def test_outline_endings(self):
        rows = S.outline(self.text)
        self.assertIn(self.APPLICATION, [r["last"] for r in rows])
        for start, tag in self.TAGS.items():
            self.assertIn(tag, next(r["tags"] for r in rows if r["last"].startswith(start)), start)


class V14FixtureTests(V14Fixture, unittest.TestCase):
    PATH = FIXTURE
    RELATIVE, RIDER, CLOSER = "just as confident", "evidence of how much", "So I can support both changes"
    APPLICATION = "If the council asks residents to give up free parking, I want to be able to show them exactly where the money goes."
    PARAS, PARA_AT = 7, (5, "My view on the revenue question is more provisional")
    TAGS = {"So I can support": "summary closer", "Downtown lots rebuilt": "rider",
            "If the council asks": "application?", "As a future planner": "application?"}


@unittest.skipUnless(os.path.exists(LOCAL), "local only: tests/local/doctrinal_rewrite_v1_3.txt is not shipped")
class V14LocalTests(V14Fixture, unittest.TestCase):
    PATH = LOCAL
    RELATIVE, RIDER, CLOSER = "just as confident", "evidence of how careful", "So I can trust all of it"
    APPLICATION = "If these 66 books are God's complete and final Word, I want to build my life on them and help others do the same."
    PARAS, PARA_AT = 16, (10, "A high view of Scripture ought to produce obedience")
    TAGS = {"So I can trust all of it": "summary closer", "Hebrews, James, and": "rider", "If these 66 books": "application?"}


class V14CheckTests(unittest.TestCase):
    def test_hard_wrapped_prose_not_split(self):
        self.assertEqual(len(S.prose_paragraphs(PLAIN)), 1)
        self.assertEqual(len(S.prose_paragraphs("One short line.\nAnother short line.\nA third one here.")), 1)

    def test_stance_relative_frames(self):
        two = "I'm just as confident that the second view holds. Later, I'm just as sure that the third holds too. " * 1
        self.assertIn("stance_labels", S.scan(two)["findings"])
        one = "I'm just as confident that the second view holds. The third view is plain enough from the text."
        self.assertNotIn("stance_labels", S.scan(one)["findings"])

    def test_noun_rider(self):
        lex = S.load_lex()
        self.assertTrue(S.has_noun_rider("Hebrews and James took longer to win acceptance, evidence of how careful the church was.", lex))
        self.assertTrue(S.has_noun_rider("The library stayed open all night, a sign that finals had started.", lex))
        self.assertFalse(S.has_noun_rider("However, evidence that the plan worked is thin.", lex))
        self.assertFalse(S.has_noun_rider("The court heard it as evidence of fraud.", lex))

    def test_summary_closer_only_at_paragraph_end(self):
        end = "We read the whole letter twice. The second reading took an hour. So I can trust all of it, even the parts I find hard."
        mid = "So I can trust all of it, even the parts I find hard. We read the whole letter twice. The second reading took an hour."
        self.assertIn("summary_closer", S.scan(end)["findings"])
        self.assertNotIn("summary_closer", S.scan(mid)["findings"])
        self.assertNotIn("summary_closer", S.scan("We waited. The bus never came. So far nobody has explained why.")["findings"])

    def test_vague_attribution_not_in_fiction(self):
        t = "Some theologians argue that the light of nature can save. Many people believe it too. We read Romans 1 instead."
        self.assertIn("vague_attribution", S.scan(t, genre="academic")["findings"])
        self.assertNotIn("vague_attribution", S.scan(t, genre="fiction")["findings"])
        self.assertNotIn("vague_attribution", S.scan("NLRDA studies show that flat cars load faster. We used them.", genre="academic")["findings"])

    def test_sentence_floor(self):
        long_s = "The committee met on Tuesday afternoon to review the budget for the coming year and the staffing plan. "
        self.assertIn("sentence_floor", S.scan(long_s * 24, genre="academic")["findings"])
        mixed = (long_s * 4 + "Nobody objected. ") * 6
        self.assertNotIn("sentence_floor", S.scan(mixed, genre="academic")["findings"])


class HygieneAndLockTests(unittest.TestCase):
    def test_invisible_characters_counted_and_stripped(self):
        t = "The committee re\u200bviewed the\u00a0plan.\ufeff It passed."
        r = S.scan(t)
        self.assertEqual(r["findings"]["invisible_characters"]["count"], 2)
        self.assertEqual(r["findings"]["invisible_characters"]["weight"], 0.0)
        self.assertEqual(r["info"]["odd_spaces"], {"NO-BREAK SPACE": 1})
        self.assertIn("reviewed", S.normalize(t))

    def test_legitimate_joiners_ignored(self):
        self.assertEqual(S.invisible_chars("family \U0001F468\u200d\U0001F469 and \u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645"), {})

    def test_invisible_does_not_change_index(self):
        base = S.scan(PLAIN)["index"]
        self.assertEqual(S.scan(PLAIN.replace("standup", "stand\u200bup"))["index"], base)

    def test_protected_terms(self):
        o = "We used the Kepler survey and the Gaia catalog. The Kepler survey was small."
        n = "We used the Kepler survey and a star catalog."
        d = S.diff(o, n, protect=S.parse_terms("Kepler survey, Gaia catalog; Zeta"))
        self.assertIn("protected:Gaia catalog", d["missing_locked"])
        self.assertNotIn("protected:Kepler survey", d["missing_locked"])
        p = {x["term"]: (x["before"], x["after"]) for x in d["protected"]}
        self.assertEqual(p["Kepler survey"], (2, 1))
        self.assertEqual(p["Zeta"], (0, 0))

    def test_verbatim_runs(self):
        o = 'The budget for the survey was far too small for the work we planned. She said "one two three four five six seven eight nine".'
        n = 'We cut corners. The budget for the survey was far too small for the work. She said "one two three four five six seven eight nine".'
        runs = S.verbatim_runs(o, n)
        self.assertEqual(runs, ["The budget for the survey was far too small for the work"])
        self.assertEqual(S.verbatim_runs(o, "Nothing in common here at all, not even a little bit of it."), [])

    def test_cli_protect_arg_not_read_as_file(self):
        import io, contextlib, tempfile
        with tempfile.TemporaryDirectory() as td:
            a, b = os.path.join(td, "a.txt"), os.path.join(td, "b.txt")
            Path(a).write_text("We used the Gaia catalog for every star in the sample.")
            Path(b).write_text("Every star in the sample came from a catalog.")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                S.main(["slopscan.py", "diff", a, b, "--protect", "Gaia catalog", "--genre", "academic"])
            self.assertIn("protected:Gaia catalog", buf.getvalue())


class PrefsAndLimitsTests(unittest.TestCase):
    def prefs_file(self, td, body):
        path = os.path.join(td, "preferences.md")
        Path(path).write_text(body)
        return path

    def test_load_prefs_layering(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            a = self.prefs_file(td, "---\nban: semicolons, dashes   # comment\nmax_sentence_words:\n---\nnotes")
            b = os.path.join(td, "b.md")
            Path(b).write_text("---\nban: colon\nwords_per_page: 500\n---\n")
            p = S.load_prefs([a, os.path.join(td, "missing.md"), b])
            self.assertEqual(p["ban"], {"colon"})
            self.assertEqual(p["words_per_page"], 500)
            self.assertEqual(len(p["sources"]), 2)
            self.assertEqual(S.load_prefs([a])["ban"], {"semicolon", "dash"})

    def test_request_overrides_can_reset_or_inherit(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            base = self.prefs_file(td, "---\nban: dash\ncontractions: no\nmax_sentence_words: 12\n---\n")
            override = Path(td, "override.md")
            override.write_text("---\nban: none\ncontractions:\nmax_sentence_words: default\n---\n")
            prefs = S.load_prefs([base, override])
            self.assertEqual(prefs["ban"], set())
            self.assertEqual(prefs["contractions"], "no")
            self.assertIsNone(prefs["max_sentence_words"])
            override.write_text("---\nban: semicolom\n---\n")
            with self.assertRaisesRegex(ValueError, r"override\.md:2: invalid punctuation ban"):
                S.load_prefs([base, override])

    def test_blank_template_bans_nothing(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            template = self.prefs_file(td, "---\nban:\nmax_sentence_words:\ncontractions:\n---\n")
            p = S.load_prefs([template])
        self.assertEqual(p["ban"], set())
        self.assertEqual(p["sources"], [])

    def test_banned_punctuation_skips_allowed_spans(self):
        prefs = dict(ban={"semicolon", "dash"})
        t = ('The church recognized the canon; it did not create it. Jonah ran \u2014 and God followed (Jonah 1:3; 4:6\u201311). '
             'Pages 4-6 and a well-known idea -- grace -- matter. He said "wait; listen \u2014 now".')
        v = S.check_prefs(t, prefs)
        self.assertEqual(v["semicolon"]["count"], 1)
        self.assertEqual(v["dash"]["count"], 3)
        self.assertEqual(S.check_prefs("A well-known, long-term plan for 2019-2020 (Smith 4; Jones 7).", prefs), {})
        self.assertEqual(S.check_prefs("The estimates agree (Smith et al., 2020; Jones & Stone, 2021).", prefs), {})

    def test_colon_label_allowed(self):
        v = S.check_prefs("Statement: Scripture is true.\nThe reason is simple: it says so.", dict(ban={"colon"}))
        self.assertEqual(v["colon"]["count"], 1)

    def test_short_prose_and_numbered_asides_are_checked(self):
        prefs = dict(ban={"colon", "semicolon"}, max_sentence_words=6, colon_labels={"action owner"})
        text = "Action owner: Dana.\n\nOne thing: keep the old file (version 2; see below)."
        self.assertEqual({key: value["count"] for key, value in S.check_prefs(text, prefs).items()},
                         dict(colon=1, semicolon=1, max_sentence_words=1))
        self.assertEqual(S.check_prefs("I kept the original form and sent it to the office.", prefs)
                         ["max_sentence_words"]["count"], 1)

    def test_sentence_cap(self):
        long_s = "This sentence keeps going and going with one clause after another until it is far too long to read easily at all. "
        v = S.check_prefs(long_s + "Short one.", dict(ban=set(), max_sentence_words=15))
        self.assertEqual(v["max_sentence_words"]["count"], 1)

    def test_parse_range(self):
        self.assertEqual(S.parse_range("375"), (None, 375))
        self.assertEqual(S.parse_range("2-3"), (2, 3))
        self.assertEqual(S.parse_range("300 to 375"), (300, 375))
        self.assertEqual(S.parse_range("=3", "sentences"), (3, 3))
        with self.assertRaises(ValueError):
            S.parse_range("about three")
        with self.assertRaises(ValueError):
            S.parse_range("10-3")
        with self.assertRaises(ValueError):
            S.parse_range("2.5", "words")

    def test_limits(self):
        t = "# Title\n\n" + "One two three four five. " * 20
        lim = S.check_limits(t, dict(words=(None, 90), sentences=(25, 30), pages=(None, 1)))
        st = {c["limit"]: c["status"] for c in lim["checks"]}
        self.assertEqual(lim["words"], 101)
        self.assertEqual(st, dict(words="OVER", sentences="UNDER", pages="ok"))
        self.assertEqual([c for c in lim["checks"] if c["limit"] == "words"][0]["over_by_words"], 11)

    def test_limits_compare_before_rounding(self):
        lim = S.check_limits("word " * 551, dict(pages=S.parse_range("2")))
        self.assertEqual(lim["pages_est"], 2.0)
        self.assertEqual(lim["checks"][0]["status"], "OVER")
        exact = S.check_limits("One sentence.", dict(sentences=S.parse_range("=3")))
        self.assertEqual(exact["checks"][0]["status"], "UNDER")

    def test_strict_cli_and_qualifying_override(self):
        import contextlib, io, tempfile
        with tempfile.TemporaryDirectory() as td:
            text = Path(td, "draft.txt")
            text.write_text("I kept this; the rest can go.")
            base = self.prefs_file(td, "---\nban: semicolon\n---\n")
            clear = Path(td, "clear.md")
            clear.write_text("---\nban: none\n---\n")
            args = ["slopscan.py", "scan", str(text), "--no-prefs", "--prefs", base]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(S.main(args), 0)
                self.assertEqual(S.main(args + ["--strict"]), 1)
                self.assertEqual(S.main(args + ["--strict", "--prefs", str(clear)]), 0)
                self.assertEqual(S.main(args + ["--strict", "--prefs", str(clear), "--sentences", "=2"]), 1)
                diff = ["slopscan.py", "diff", str(text), str(text), "--no-prefs", "--strict"]
                self.assertEqual(S.main(diff + ["--protect", "absent"]), 1)
                self.assertEqual(S.main(diff + ["--protect", "the rest"]), 0)
                a = Path(td, "a.txt"); b = Path(td, "b.txt")
                a.write_text("Dali argued that the dose was 5 mg.")
                b.write_text("The artist argued that the dose was five milligrams.")
                self.assertEqual(S.main(["slopscan.py", "diff", str(a), str(b),
                                         "--no-prefs", "--strict"]), 1)
                a.write_text("the plan is clear")
                b.write_text("the plan is easy to follow")
                self.assertEqual(S.main(["slopscan.py", "diff", str(a), str(b),
                                         "--no-prefs", "--strict"]), 0)
                long_a = " ".join(["word"] * 100)
                long_b = " ".join(["word"] * 70)
                a.write_text(long_a); b.write_text(long_b)
                drift = ["slopscan.py", "diff", str(a), str(b), "--no-prefs", "--strict"]
                self.assertEqual(S.main(drift), 1)
                self.assertEqual(S.main(drift + ["--max-change", "50"]), 0)
                outline_text = " ".join(f"Sentence {i} is here." for i in range(1, 10))
                a.write_text(outline_text)
                self.assertEqual(S.main(["slopscan.py", "outline", str(a)]), 0)

    def test_prefs_command_survives_missing_files(self):
        import io, contextlib, tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            real = os.path.join(d, "preferences.md")
            with open(real, "w") as fh:
                fh.write("---\nban: semicolon\n---\n")
            saved = list(S.PREF_PATHS)
            S.PREF_PATHS[:] = [real, os.path.join(d, "missing.md")]
            try:
                out = io.StringIO()
                with contextlib.redirect_stdout(out), patch.dict(os.environ, {"SLOP_NO_MORE_BUNDLED_PREFS": "0"}):
                    code = S.main(["slopscan.py", "prefs"])
            finally:
                S.PREF_PATHS[:] = saved
        self.assertEqual(code, 0)
        self.assertIn("ban: semicolon", out.getvalue())
        self.assertIn("(no file at", out.getvalue())

    def test_scan_and_diff_carry_prefs_and_limits(self):
        prefs = dict(ban={"semicolon", "dash"}, sources=["x"], words_per_page=275)
        r = S.scan(PLAIN, prefs=prefs, limits=dict(words=(None, 20)))
        self.assertIn("semicolon", r["prefs"]["violations"])
        self.assertEqual(r["limits"]["checks"][0]["status"], "OVER")
        d = S.diff(PLAIN, PLAIN.replace(";", "."), prefs=prefs)
        self.assertEqual(d["prefs"]["before"], {"semicolon": 1})
        self.assertEqual(d["prefs"]["violations"], {})
        self.assertIsNone(S.scan(PLAIN)["prefs"])


class OverlapProfileDocxTests(unittest.TestCase):
    SRC = ("Hedging lets writers present claims with appropriate caution and invite readers to weigh the evidence. "
           "Much of the research on hedging attempts to define it theoretically and functionally across disciplines.")

    def test_overlap_finds_unquoted_runs_only(self):
        paper = ('I think hedging matters. Much of the research on hedging attempts to define it theoretically, '
                 'and as one writer says, "Hedging lets writers present claims with appropriate caution and invite readers to weigh the evidence."')
        o = S.overlap(paper, [("reading.txt", self.SRC)])
        self.assertEqual(o["sources"][0]["runs"], ["Much of the research on hedging attempts to define it theoretically and"])
        self.assertGreater(o["covered_pct"], 0)
        self.assertEqual(S.overlap("Nothing here comes from the reading at all, not one phrase.", [("r", self.SRC)])["covered_words"], 0)

    def test_overlap_min_words(self):
        paper = "Writers present claims with appropriate caution here."
        self.assertEqual(S.overlap(paper, [("r", self.SRC)])["sources"][0]["count"], 0)
        self.assertEqual(S.overlap(paper, [("r", self.SRC)], n=5)["sources"][0]["count"], 1)

    def test_overlap_does_not_combine_matches_at_different_source_locations(self):
        source = "the river meets the valley before the crest diversion river meets the valley before the crest turns"
        draft = "the river meets the valley before the crest turns"
        result = S.overlap(draft, [("source", source)])
        self.assertEqual(result["covered_words"], 9)
        self.assertEqual(result["sources"][0]["words"], 9)
        self.assertEqual(sorted(result["sources"][0]["runs"]), [
            "river meets the valley before the crest turns",
            "the river meets the valley before the crest",
        ])

    def test_overlap_finds_unquoted_draft_wording_inside_a_source_quote(self):
        phrase = "the river meets the valley before the crest"
        quoted = '"' + phrase + '"'
        self.assertEqual(S.overlap(phrase, [("source", quoted)])["covered_words"], 8)
        self.assertEqual(S.overlap(quoted, [("source", phrase)])["covered_words"], 0)
        self.assertEqual(S.verbatim_runs(quoted, phrase), [])

    def test_profile_gaps(self):
        sample = ("I don't love long sentences. I'm short and plain. It's how I talk, and I'd rather keep it that way. " * 16)
        draft = ("The implementation of the comprehensive organizational methodology necessitates considerable deliberation regarding "
                 "institutional responsibilities and the establishment of collaborative frameworks across departments. " * 6)
        c = S.compare_profiles(sample, draft)
        keys = {g["metric"] for g in c["gaps"]}
        self.assertTrue({"sent_mean", "contractions_k", "long_words_pct", "nominal_100"} <= keys, keys)
        self.assertEqual(S.compare_profiles(sample, sample)["gaps"], [])
        self.assertFalse(c["sample_too_short"])

    def test_empty_profile_has_no_sentences_or_gap_advice(self):
        result = S.compare_profiles("", PLAIN)
        self.assertEqual(result["sample"]["sentences"], 0)
        self.assertEqual(result["sample"]["short8"], 0)
        self.assertEqual(result["gaps"], [])

    def test_contractions_preference(self):
        v = S.check_prefs('I can\'t go. She said "don\'t" twice. It is fine.', dict(ban=set(), contractions="no"))
        self.assertEqual(v["contractions"]["count"], 1)
        self.assertEqual(S.check_prefs("I can't go.", dict(ban=set(), contractions="yes")), {})

    def test_read_docx(self):
        import tempfile, zipfile
        xml = ('<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
               '<w:p><w:r><w:t>First </w:t></w:r><w:r><w:t>paragraph.</w:t></w:r></w:p><w:p></w:p>'
               '<w:p><w:r><w:t>Second</w:t><w:tab/><w:t>one.</w:t></w:r></w:p></w:body></w:document>')
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.docx")
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("word/document.xml", xml)
            self.assertEqual(S.read(path), "First paragraph.\n\nSecond\tone.")


class SkillFileTests(unittest.TestCase):
    ROOT = os.path.join(HERE, "..")

    def test_named_files_exist(self):
        with open(os.path.join(self.ROOT, "SKILL.md"), encoding="utf-8") as fh:
            named = set(re.findall(r"`((?:prompts|scripts|references)/[\w./]+)`", fh.read()))
        self.assertIn("prompts/meaning_check.txt", named)
        for path in named:
            self.assertTrue(os.path.exists(os.path.join(self.ROOT, path)), path)

    def test_prompts_have_no_template_slots(self):
        # step 7 and cross_review.sh send these files as written, followed only by the two texts
        for name in ("meaning_check.txt", "cross_review.txt"):
            with open(os.path.join(self.ROOT, "prompts", name), encoding="utf-8") as fh:
                self.assertNotRegex(fh.read(), r"\{[A-Z_]+\}", name)


class VerifyTests(unittest.TestCase):
    def cli(self, *args):
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            return S.main(["slopscan.py", *args])

    def files(self, d, a, b):
        pa, pb = Path(d, "a.txt"), Path(d, "b.txt")
        pa.write_text(a, encoding="utf-8")
        pb.write_text(b, encoding="utf-8")
        return str(pa), str(pb)

    def test_blocks_time_phrase_change(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            a, b = self.files(d, "Send the IDs before Friday.", "Send the IDs by Friday.")
            self.assertEqual(self.cli("verify", a, b, "--mode", "polish", "--no-prefs"), 1)

    def test_blocks_noop_rewrite(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            text = " ".join(["word"] * 100)
            a, b = self.files(d, text, text)
            self.assertEqual(self.cli("verify", a, b, "--mode", "rewrite", "--no-prefs"), 1)

    def test_blocks_heavy_polish(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            a, b = self.files(d, " ".join(["word"] * 100), " ".join(["different"] * 100))
            self.assertEqual(self.cli("verify", a, b, "--mode", "polish", "--no-prefs"), 1)

    def test_passes_clean_small_edit(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            a, b = self.files(d, "the plan is clear and the room is booked",
                              "the plan is clear and the room is reserved")
            self.assertEqual(self.cli("verify", a, b, "--no-prefs"), 0)

    def test_doctor_returns_zero(self):
        self.assertEqual(self.cli("doctor"), 0)

    def test_version_matches_skill_file(self):
        skill = Path(S.__file__).resolve().parents[1] / "SKILL.md"
        expected = re.search(r'version:\s*"?([\w.-]+)', skill.read_text(encoding="utf-8")).group(1)
        self.assertEqual(S.skill_version(), expected)
        self.assertEqual(self.cli("version"), 0)


if __name__ == "__main__":
    unittest.main()
