# AGENTS.md

## 1. Eight Honors and Eight Shames

1. Shame on guessing interfaces; honor careful consultation.
2. Shame on vague execution; honor seeking confirmation.
3. Shame on blindly imagining business; honor human confirmation.
4. Shame on inventing interfaces; honor reusing existing ones.
5. Shame on skipping verification; honor proactive testing.
6. Shame on breaking architecture; honor following conventions.
7. Shame on pretending to understand; honor honest ignorance.
8. Shame on blind modification; honor cautious refactoring.

## 2. Agent Working Rules

1. Use first-principles thinking; first confirm the real goals, constraints, and success criteria, and do not apply conventions by default.
2. For simple questions, answer directly; for complex questions, use `answer-me-with-html`.
3. Write pitfalls encountered into the project's `HANDOFF.md`; before executing a new task, check `HANDOFF.md` first to avoid repeating past pitfalls.
4. For tasks involving release, deployment, or production environments, include performance overhead in design and acceptance criteria.
5. UI: Avoid unnecessary secondary labels and descriptions. Let the layout do the explaining.

## 3. HANDOFF.md Format Reference

`HANDOFF.md` must be written in English and follow the format reference below:

```markdown
# HANDOFF.md

This document records traps, pitfalls, edge cases, and lessons learned across development, deployment, and configuration tasks.

> **Rule for Agents:**  
> 1. Check this file **before starting any new task** to avoid repeating past mistakes.  
> 2. Append new findings and pitfalls encountered during tasks immediately.

---

## Pitfall Log & Lessons Learned

| Date | Category | Issue / Trap Encountered | Root Cause & Solution |
| :--- | :--- | :--- | :--- |
| *(Initial)* | Setup | Placeholder | Document issues here as they are resolved. |
| 2026-11-21 | Tooling | Scripts with multiprocessing spawn cannot run through a heredoc | `_fixup_main_from_path` cannot resolve `<stdin>`; write the script to a file with an `if __name__ == "__main__"` guard, then run it with `uv run python <file>`. |
```

The live pitfall log is the project root's own `HANDOFF.md`; the example row above only illustrates the expected shape (date, category, concrete trap, and the root cause with its fix).
