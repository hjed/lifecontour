---
name: preparing-for-commit
description: review this before making any commit
---

**Under no circumstances commit with --no-verify, the precommit hooks are critical and CI will imediately fail if they are not run.**

When you are preparing for a commit please consider the following:

1. Refer back the implementation plan and ensure we've implemented what we expected to. Also check any iteration or task documents that we were referencing. If these are incorrect consider if we need to make changes before commiting. IF any work has been deffered - it must be reflected on a future task in an itteration doc, or if we're not working on an itteration then in a github issue

2. Check that you have recently run *ALL* unit tests for the type of code you've touched (backend, frontend, core_shared, etc). If not, run them now. If there are failures, fix them before commiting. Ensure your fixes align with your implementation plan and any specification you were provided.

3. If you have made backend changes or changes to core_shared run the backend integration tests.

4. If you have made core_shared or worker changes make sure you've run the relevant worker integration tests.

5. If you've made frontend tests ensure you've at least run the e2e tests related to your changes. If you've made significant changes consider running all of them.

6. Remove any scratch or temporary files you've created as part of the task. These are not wanted in the repository.

7. If you changed UI code outside `/plan-iteration`, have a subagent review the diff against the plan and spec using the UI review checklist in `.claude/commands/plan-iteration.md` → Phase 4 ([link](../../commands/plan-iteration.md#ui-review-checklist)), and deal with what it reports.

For each of these steps the recent run should have been after all file changes were done.

Only once you've done all of the above should you consider making a commit. Reapt the process if you make changes

DO NOT make commit names such as "fix pr comments", the commit message should reflect what the commit actually changes. If you are updating a previous change that hasn't been merged yet its often better to amend the previous commit.

# Handling the precomit hook output/failures
After implementing changes, run all tests, pre-commit hooks (ruff, prettier), and quality gates before raising a PR; re-stage any files reformatted by hooks.

If the `typescript check (frontend)` hook fails with `Cannot find module '../../../src/app/<route>/page.js'`, the cause is a stale `frontend/.next/dev/types/validator.ts`. `next dev`, started by Playwright, writes that file, and it imports every route page it saw. So E2E run on a higher stack layer breaks the check on a lower one. The failure aborts the commit or amend. Run `rm -rf frontend/.next/dev/types`, commit again, and check with `git log -1` that the commit actually landed.

If the lock files are changed, they should be committed
