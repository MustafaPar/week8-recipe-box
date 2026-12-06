You are one of two coding agents working on the Recipe Box FastAPI app at the same time. Another agent is implementing a different task in a different git worktree.

Your workspace: <courses>\recipe-task-b (git worktree on branch task-b; the app is in its starter/ folder). Python interpreter: <courses>\week8-recipe-box\.venv\Scripts\python.exe (shared, read-only for you: do not pip install anything).

Task 2 from starter/docs/TASKS.md, "Tag filter": `GET /recipes?tag=breakfast` returns only recipes with that tag.
Without `tag`, `GET /recipes` must behave exactly as before. Decide and test whether tag matching is case-sensitive.

Isolation rules (so the two agents do not collide):
- Read and write files ONLY inside <courses>\recipe-task-b. Never open, edit or run anything in the other worktree or in <courses>\week8-recipe-box (the only exception: running the shared Python interpreter above).
- Stay on branch task-b. Do not merge, rebase, push, or touch other branches.
- Do not start a server; use FastAPI's TestClient in pytest.
- Change only starter/main.py and starter/test_main.py. Add your endpoint/code and tests as a self-contained block; do not reformat or reorder existing code.

Done means: the task works, pytest tests cover the success path and the edge cases above, all tests pass (run pytest from starter/), files keep LF line endings, and your work is committed on task-b in one commit whose message ends with the line:
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

Report: the commit hash, a short diff summary, the decisions you made on edge cases, and the pytest output.
