# Source control, review and release flow

Recommended Git approach:

- `main`: tested, releasable version only.
- `feature/<short-name>`: one change, issue-linked branch.
- `fix/<issue-id>-<short-name>`: reproducible defect fix.
- Open a pull request, attach a Bugzilla issue ID, include tests and a screenshot for visual changes, and request one peer review.
- Merge only after Python unit tests and Maven/JUnit 5 tests pass. Jenkins should build both container images before a tagged release.

Example workflow:

```bash
git init
git add .
git commit -m "feat: create Deal-It shopping assistant"
git branch -M main
git remote add origin <your-git-server-repository-url>
git push -u origin main

git checkout -b feature/review-insights
# edit code and tests
git add .
git commit -m "feat: add review insight pipeline"
git push -u origin feature/review-insights
```

Do not commit `.env`, API keys, local SQLite files, `.venv`, or `ranking-service/target`. `.gitignore` excludes those paths. Use protected branches and pull requests on the Git server used by the course.


## Git client and Git server scenario

The Git CLI (or Eclipse/STS Git tooling) is the client: clone, inspect diffs, create branches, commit changes and push. GitHub/GitLab/Bitbucket or the faculty's self-hosted Git service is the server: it stores the remote repository and supports pull/merge requests, access permissions and review. The project does not require a custom Git server embedded in Deal-It. Use the faculty-designated server for the practical demonstration and show the local client history plus the remote commit/branch view.
