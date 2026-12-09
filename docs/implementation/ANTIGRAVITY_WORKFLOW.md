# Antigravity Workflow

1. Give Antigravity one task prompt.
2. Ask it to inspect the relevant docs and current code.
3. Require a short plan and proposed file list before implementation.
4. Approve or correct the plan.
5. Let it implement only the approved task.
6. Require tests and actual command output.
7. Review the diff manually.
8. Run tests independently where possible.
9. Verify acceptance criteria.
10. Update `BUILD_PROGRESS.md` only after verification.

At the start of each new session, provide the project README, relevant architecture docs, current build progress and the exact task. Do not ask it to regenerate the whole project. It must not alter architecture, add dependencies or touch unrelated modules without approval.
