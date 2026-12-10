# Scoped edits and detector reports

For a request limited to a passage, choose the smallest line range that contains it. The rest of the source is protected byte for byte. When the scope is narrower than a full line, protect the remaining words separately and compare them before accepting the replacement. For formatted documents, use a document-aware editor to replace the selected text in place. The assembler takes UTF-8 text and Markdown.

1. Write the editorial request to a temporary brief file. Put any supplied detector information in a separate report file, including highlights or comments tied to the report. Keep the draft file as the user supplied it. For a report-only request, accept the original without generating a replacement.
2. Prepare the request and save the assembly plan. Use `--shape paragraph` when editing a prose opener or another passage that should stay one paragraph. This adds the requirement to the editor's brief and checks the replacement before assembly. For lists or multiple paragraphs, omit the shape flag. Omit `--lines` when the user asks to edit the full draft. Line numbers start at 1 and both endpoints are included.

   ```sh
   python3 scripts/scoped_edit.py prepare draft.txt plan.json --brief brief.txt --lines 1:2 --shape paragraph
   ```

3. Send only the printed `brief` and `draft` to the editor, along with the applicable editing guidance. If the user supplied a detector report, use a fresh context when available and authorized. Before approving the replacement, compare it with the selected source using the [claims checklist](../prompts/meaning_check.txt). Pay particular attention to new tasks, durations, quantities, commitments, and deadline boundaries. A paragraph-shaped candidate can still add an unsupported claim. Check style preferences on the replacement and document-wide constraints on the assembled draft. If a document-wide constraint cannot be met within the selected lines, preserve the protected text and report the conflict. Save the accepted replacement alone in a text file. For zero edits, omit `--replacement`.
4. Assemble the accepted text. When supplied, the report generates a separate `report_note` field. Copy the final text exactly or use `--output` to write it to a new file. Review notes after assembly without editing the accepted text.

   ```sh
   python3 scripts/scoped_edit.py finish draft.txt plan.json --replacement passage.txt --report report.json --output draft_revised.txt
   ```

With `--shape paragraph`, `finish` rejects a replacement with multiple paragraphs, common Markdown block markers, or placeholders such as `[TODO: …]`. Soft line wrapping inside a paragraph is allowed. A rejection leaves the output file unwritten. Retry once with the specific shape or claim findings and the same original passage, then accept the original if the revised candidate still fails.

For `report.json`, use the fields the user supplied. Leave absent fields out.

```json
{
  "detector": "ZeroGPT",
  "date": "2026-12-02",
  "label": "Most Likely Human",
  "ai_percent": 98,
  "highlights": "the whole email body"
}
```

If the draft changed after preparation, generate a new plan from the current original. If scripts are unavailable, copy untouched passages from the original when assembling the reply. Keep quoted text, list numbering, and surrounding whitespace where the editing request protects them.
