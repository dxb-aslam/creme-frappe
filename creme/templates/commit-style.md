# Commit style

creme installed this file. Edit it to match how you write; creme won't overwrite it.

- One line. Usually 4 to 10 words. No body unless something needs explaining.
- Imperative mood, present tense: "Add", "Fix", "Use", "Drop", "Move", "Rename", "Record".
- Sentence case. First word capitalised, rest lower case except names (Frappe, ERPNext, GitHub).
- No prefixes like feat:, fix:, chore:. No scope in brackets. No trailing period.
- Say what changed in plain words, often with the reason folded in:
  "Wait for MariaDB to come up after a restart",
  "Answer yes when bench asks to overwrite the Procfile",
  "Default the workspace folder to creme in the current folder".
- Fixes are named by what now works or what was wrong, not by the word "bug":
  "Fix Google sign-in: Frappe v15 split login_via_google into two halves".
- A colon is fine to add a short reason after the main clause.
- Releases: "Release <Name> <version> with <short list>".
- Commits are yours: your git name and email, nothing else. No emoji, no trailers, no mention of tools or assistants.
