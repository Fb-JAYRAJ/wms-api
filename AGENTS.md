# Project rules
Read Design_Round.md first; it is the source of truth. Do not remove or weaken any requirement in it.
- Small, readable, consistently structured code. No dead code, no unused dependencies, no placeholder TODOs.
- Never commit secrets. Never hard-code hosted credentials. Demo passwords come only from EVAL_* env vars.
- Always return complete files when asked to change a file, not fragments.
- Every behaviour you add must be covered by a test, or explicitly listed as untested in the README.
- After each task, run the relevant tests and paste the real output. Never claim a test passed without running it.
- If a requirement is ambiguous, choose the simplest reasonable option and record it in DESIGN.md.
