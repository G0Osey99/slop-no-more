import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import scoped_edit


class ScopedEditTests(unittest.TestCase):
    def test_opening_replacement_keeps_utf8_prefix_and_numbered_suffix(self):
        prefix = "Handoff for Zoë\r\n\r\n".encode()
        opening = b"Here are the key details.\r\n\r\n"
        suffix = b"1. Assign 5 cases to Dana and 8 to Lee.  \r\n2. If the import fails, ask Lee before noon.\r\n"
        original = prefix + opening + suffix
        request, plan = scoped_edit.prepare(original, "Polish the opening only.", (3, 3))
        self.assertEqual(request, {"brief": "Polish the opening only.", "draft": "Here are the key details."})
        self.assertEqual(scoped_edit.assemble(original, plan, b"Please follow these steps.\n"),
                         prefix + b"Please follow these steps.\r\n\r\n" + suffix)
        self.assertEqual(scoped_edit.assemble(original, plan), original)

    def test_empty_replacement_and_final_line_without_newline(self):
        original = b"Heading\nOpening"
        _, plan = scoped_edit.prepare(original, "Edit line two.", (2, 2))
        self.assertEqual(scoped_edit.assemble(original, plan, b""), b"Heading\n")
        self.assertEqual(scoped_edit.assemble(original, plan, b"Updated"), b"Heading\nUpdated")
        with self.assertRaisesRegex(ValueError, "source changed"):
            scoped_edit.assemble(original + b".", plan, b"Updated")
        with self.assertRaisesRegex(ValueError, "line range"):
            scoped_edit.prepare(original, "Edit line three.", (3, 3))

    def test_paragraph_shape_rejects_structure_and_placeholders(self):
        original = b"Here are the key details.\r\n\r\n1. Bring the spare key.  \r\n"
        request, plan = scoped_edit.prepare(original, "Polish the opening.", (1, 1), "paragraph")
        self.assertIn("one standalone prose paragraph", request["brief"])
        self.assertNotIn("spare key", request["draft"])
        failures = (
            ("Review the next steps.\n\n1. …", "list markers"),
            ("Start here.\n2) Arrive early.", "list markers"),
            ("- Bring a sign.", "list markers"),
            ("# Introduction", "headings"),
            ("One block.\n\nAnother block.", "one nonempty paragraph"),
            ("Read these steps. [TODO: name the room]", "placeholder"),
            ("…", "placeholder"),
            ("", "one nonempty paragraph"),
        )
        for candidate, error in failures:
            with self.subTest(candidate=candidate), self.assertRaisesRegex(ValueError, error):
                scoped_edit.assemble(original, plan, candidate.encode())
        self.assertEqual(scoped_edit.assemble(original, plan), original)
        self.assertEqual(
            scoped_edit.assemble(original, plan, b"Read the setup steps\nbefore the room opens.\n"),
            b"Read the setup steps\nbefore the room opens.\r\n\r\n1. Bring the spare key.  \r\n",
        )
        with self.assertRaisesRegex(ValueError, "explicit line range"):
            scoped_edit.prepare(original, "Polish the opening.", shape="paragraph")

    def test_cli_rejects_bad_replacement_before_writing_output(self):
        script = [sys.executable, str(SCRIPTS / "scoped_edit.py")]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            original, brief, plan, replacement, output = (
                root / name for name in ("draft.txt", "brief.txt", "plan.json", "edit.txt", "final.txt")
            )
            original.write_bytes(b"Some opening.\n\n1. Keep this step.\n")
            brief.write_text("Edit the opening.", encoding="utf-8")
            subprocess.run([*script, "prepare", original, plan, "--brief", brief,
                            "--lines", "1", "--shape", "paragraph"], capture_output=True, check=True)
            replacement.write_text("Read below.\n\n1. A newly invented step.\n", encoding="utf-8")
            result = subprocess.run([*script, "finish", original, plan, "--replacement", replacement,
                                     "--output", output], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn("list markers", result.stderr)
            self.assertFalse(output.exists())
            replacement.write_text("Follow the steps below.\n", encoding="utf-8")
            subprocess.run([*script, "finish", original, plan, "--replacement", replacement,
                            "--output", output], capture_output=True, check=True)
            self.assertEqual(output.read_bytes(), b"Follow the steps below.\n\n1. Keep this step.\n")

    def test_report_note_uses_supplied_fields_and_flags_conflict(self):
        note = scoped_edit.detector_note(dict(detector="ZeroGPT", date="2026-12-02",
                                             label="Most Likely Human", ai_percent=98,
                                             highlights="the whole email body"))
        for part in ("ZeroGPT", "2026-12-02", "Most Likely Human", "98%", "whole email body", "conflict"):
            self.assertIn(part, note)
        self.assertNotIn("conflict", scoped_edit.detector_note(dict(label="Most Likely AI", ai_percent=98)))
        with self.assertRaisesRegex(ValueError, "from 0 to 100"):
            scoped_edit.detector_note(dict(ai_percent=101))

    def test_cli_keeps_final_text_identical_across_report_conditions(self):
        def invoke(*args):
            return json.loads(subprocess.check_output(
                [sys.executable, str(SCRIPTS / "scoped_edit.py"), *map(str, args)], text=True))

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            original, brief, plan = (root / name for name in ("draft.txt", "brief.txt", "plan.json"))
            text = b"I can confirm after 9 a.m.\r\n"
            original.write_bytes(text)
            brief.write_text("Check only for reader-facing issues.", encoding="utf-8")
            request = invoke("prepare", original, plan, "--brief", brief)
            self.assertEqual(set(request), {"brief", "draft"})
            base = invoke("finish", original, plan)
            accepted = root / "accepted.txt"
            accepted.write_bytes(b"I can confirm after the handoff.\r\n")
            edited = invoke("finish", original, plan, "--replacement", accepted)
            self.assertTrue(edited["changed"])
            for label in ("Most Likely AI", "Most Likely Human"):
                report = root / "report.json"
                report.write_text(json.dumps(dict(label=label, ai_percent=98)), encoding="utf-8")
                output = root / (label + ".txt")
                outcome = invoke("finish", original, plan, "--report", report, "--output", output)
                self.assertEqual(outcome["final_text"], base["final_text"])
                self.assertFalse(outcome["changed"])
                self.assertEqual(output.read_bytes(), text)
                self.assertIn(label, outcome["report_note"])
                self.assertIn("98%", outcome["report_note"])
                edited_with_report = invoke("finish", original, plan, "--replacement", accepted,
                                            "--report", report)
                self.assertEqual(edited_with_report["final_text"], edited["final_text"])


if __name__ == "__main__":
    unittest.main()
