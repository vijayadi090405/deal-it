# Bugzilla issue workflow

Deal-It is not hard-wired to a Bugzilla server because each course environment has its own URL and credentials. Track defects in your faculty/team Bugzilla project and link each issue to the commit or pull request.

Suggested product/component: `Deal-It / Search`, `Deal-It / Ranking`, `Deal-It / UI`, `Deal-It / Deployment`.

Required bug report fields:

- Summary: observable failure, e.g. `Price sorting puts unknown prices first`.
- Version/build and environment: Windows version, Python version, browser, Deal-It Git commit.
- Steps to reproduce, actual result, expected result.
- Search query (remove keys/private data), source URL if public, and a screenshot/log snippet.
- Severity and priority agreed by the team.

Lifecycle: `NEW → ASSIGNED → IN_PROGRESS → RESOLVED → VERIFIED → CLOSED`. Reopen with a new reproducible example if the fix does not hold. Do not paste API keys, private account data, or full environment files into bug attachments.


## Demonstration scenario

Create a Bugzilla ticket such as `Price ceiling shows a listing above ₹500` with the exact query, retailer source, screenshot, observed/expected behaviour and build commit. Link the ticket in the `fix/<issue-id>-budget-filter` branch/commit, add a regression test for `under 500rs`, and move the ticket to `VERIFIED` only after the regression test and UI behaviour pass. Bugzilla is intentionally configured by the course team; this repository does not pretend to include or host a Bugzilla server.
