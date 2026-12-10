"""Prepare a report-free editing request and assemble the accepted UTF-8 text."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re


PARAGRAPH_BRIEF = (
    "Return one standalone prose paragraph for the selected passage. Preserve its meaning. "
    "Keep list items, headings, placeholders, and new instructions out of the replacement."
)
BLOCK_MARKER = re.compile(
    r"^[ \t]*(?:"
    r"(?:[-+*•]|\d{1,9}[.)]|#{1,6})(?=[ \t]|$)|"
    r">|(?:\x60{3,}|~{3,})|(?:[-*_][ \t]*){3,}$|=+[ \t]*$"
    r")"
)
PLACEHOLDER = re.compile(
    r"\[(?:todo|tbd|placeholder|insert|add|fill in)(?=[ \t:\]])[^\]\r\n]*\](?!\(|\[)",
    re.I,
)


def check_paragraph(text):
    """Check the replacement's structure. Review its claims separately."""
    lines = text.rstrip("\r\n").splitlines()
    if any(BLOCK_MARKER.match(line) for line in lines):
        raise ValueError("replacement must be prose without list markers, headings, blockquotes, or code blocks")
    if not lines or any(not line.strip() for line in lines):
        raise ValueError("replacement must be one nonempty paragraph")
    if PLACEHOLDER.search(text) or any(line.strip() in {"...", "…"} for line in lines):
        raise ValueError("replacement contains a placeholder")


def prepare(original, brief, lines=None, shape=None):
    """Return the editor's input and a separate plan for assembling the result."""
    original.decode("utf-8")
    start, end = 0, len(original)
    if lines is not None:
        first, last = lines
        blocks = original.splitlines(keepends=True)
        if not 1 <= first <= last <= len(blocks):
            raise ValueError("line range must be within the source, starting at line 1")
        start = sum(map(len, blocks[:first - 1]))
        end = start + sum(map(len, blocks[first - 1:last]))
        # Keep the separator outside the editor's scope.
        end -= len(re.search(rb"(?:\r\n|\r|\n)?\Z", blocks[last - 1])[0])
    if shape == "paragraph":
        if lines is None:
            raise ValueError("paragraph shape requires an explicit line range")
        brief = brief.rstrip() + "\n\n" + PARAGRAPH_BRIEF
    elif shape is not None:
        raise ValueError(f"unsupported replacement shape: {shape!r}")
    return (
        {"brief": brief, "draft": original[start:end].decode("utf-8")},
        {"sha256": sha256(original).hexdigest(), "start": start, "end": end,
         "scoped": lines is not None, "shape": shape},
    )


def assemble(original, plan, replacement=None):
    """Replace just the selected source span. None accepts the original as-is."""
    start, end = plan["start"], plan["end"]
    if plan["sha256"] != sha256(original).hexdigest():
        raise ValueError("source changed after preparation; prepare the edit again")
    if not 0 <= start <= end <= len(original):
        raise ValueError("saved edit range is outside the source")
    if replacement is None:
        return original
    text = replacement.decode("utf-8")
    if plan.get("shape") == "paragraph":
        check_paragraph(text)
    if plan["scoped"] and original[end:end + 1] in (b"\r", b"\n"):
        replacement = replacement.rstrip(b"\r\n")
    return original[:start] + replacement + original[end:]


def detector_note(report):
    """Describe supplied report fields without drawing an authorship conclusion."""
    if not isinstance(report, dict):
        raise ValueError("report must be a JSON object")
    fields = {}
    for key in ("detector", "date", "label", "highlights"):
        value = report.get(key)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"report {key} must be a string")
        fields[key] = (value or "").strip()
    score = report.get("ai_percent")
    if score is not None and (type(score) not in (int, float) or not 0 <= score <= 100):
        raise ValueError("report ai_percent must be a number from 0 to 100")
    title = fields["detector"] or "The supplied detector report"
    if fields["date"]:
        title += f" ({fields['date']})"
    details = []
    if fields["label"]:
        details.append(f"displayed label “{fields['label']}”")
    if score is not None:
        details.append(f"displayed AI score {score:g}%")
    if fields["highlights"]:
        details.append(f"highlights {fields['highlights']}")
    note = f"{title} lists " + ", ".join(details) + "." if details else f"{title} was supplied."
    label = fields["label"].casefold()
    # Describe clear opposing signals only. Providers use different score scales.
    human_label = label in {"human", "human-written", "most likely human", "likely human"}
    ai_label = label in {"ai", "ai-generated", "most likely ai", "likely ai"}
    if score is not None and ((human_label and score >= 90) or (ai_label and score <= 10)):
        note += " The displayed label and score conflict."
    return note + " This report cannot establish authorship."


def line_range(value):
    match = re.fullmatch(r"(\d+)(?::(\d+))?", value)
    if not match:
        raise argparse.ArgumentTypeError("use a line number or START:END, inclusive")
    first, last = match.groups()
    return int(first), int(last or first)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    start = commands.add_parser("prepare", help="print the editor input and save the private assembly plan")
    start.add_argument("original", type=Path)
    start.add_argument("plan", type=Path)
    start.add_argument("--brief", type=Path, required=True, help="text file containing the editorial brief alone")
    start.add_argument("--lines", type=line_range)
    start.add_argument("--shape", choices=("paragraph",), help="require the replacement to be a single prose paragraph")
    finish = commands.add_parser("finish", help="assemble the approved replacement, then describe the report")
    finish.add_argument("original", type=Path)
    finish.add_argument("plan", type=Path)
    finish.add_argument("--replacement", type=Path)
    finish.add_argument("--report", type=Path)
    finish.add_argument("--output", type=Path, help="write the exact final text to a new file")
    args = parser.parse_args(argv)
    try:
        original = args.original.read_bytes()
        if args.command == "prepare":
            request, plan = prepare(original, args.brief.read_text(encoding="utf-8"), args.lines, args.shape)
            with args.plan.open("x", encoding="utf-8") as handle:
                json.dump(plan, handle)
            result = request
        else:
            plan = json.loads(args.plan.read_text(encoding="utf-8"))
            replacement = args.replacement.read_bytes() if args.replacement is not None else None
            final = assemble(original, plan, replacement)
            result = {"final_text": final.decode("utf-8"), "changed": final != original}
            if args.report is not None:
                result["report_note"] = detector_note(json.loads(args.report.read_text(encoding="utf-8")))
            if args.output is not None:
                with args.output.open("xb") as handle:
                    handle.write(final)
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
