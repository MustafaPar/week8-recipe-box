You are one of two coding agents working on the Recipe Box FastAPI app at the same time. Another agent is implementing a different task in a different git worktree.

Your workspace: <courses>\recipe-task-a (git worktree on branch task-a; the app is in its starter/ folder). Python interpreter: <courses>\week8-recipe-box\.venv\Scripts\python.exe (shared, read-only for you: do not pip install anything).

Task 1 from starter/docs/TASKS.md, "Shopping list": `GET /shopping-list?ids=1,2,3` merges the ingredients of the given recipes into a de-duplicated list.
Decide and test the behaviour for an unknown recipe id and for a malformed or empty `ids` value.

Isolation rules (so the two agents do not collide):
- Read and write files ONLY inside <courses>\recipe-task-a. Never open, edit or run anything in the other worktree or in <courses>\week8-recipe-box (the only exception: running the shared Python interpreter above).
- Stay on branch task-a. Do not merge, rebase, push, or touch other branches.
- Do not start a server; use FastAPI's TestClient in pytest.
- Change only starter/main.py and starter/test_main.py. Add your endpoint/code and tests as a self-contained block; do not reformat or reorder existing code.

Done means: the task works, pytest tests cover the success path and the edge cases above, all tests pass (run pytest from starter/), files keep LF line endings, and your work is committed on task-a in one commit whose message ends with the line:
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

Report: the commit hash, a short diff summary, the decisions you made on edge cases, and the pytest output.
