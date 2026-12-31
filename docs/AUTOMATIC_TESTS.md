# Automatic tests: what each group protects

    python tools/checks/run.py server web account recovery        (or: all)

The report is `output/checks/report.md`. On GitHub the same groups run on every change to `main` and `stage-1`
(`.github/workflows/tests.yml`). They never deploy anything.

| Group | What must not go wrong |
|---|---|
| `server` | Reading models, areas and quantities, unit rules, schedules and Excel files, issues, versions, share links, who may see prices, confidential projects, one firm never seeing another. Sample models only. |
| `web` | Types and calculations of the web app; spaces from an IFC file keep their real shape. |
| `account` | Sign-in, free credits only once, credits going down, subscriptions, refunds, legal pages. Google and Paddle are stand-ins: nothing real is charged. |
| `recovery` | Backup, restore, damaged backups, a lost server, the encrypted second copy, update, automatic and manual rollback. On a throwaway server. |
| `privacy.py` (always) | No client models, databases, keys or names of private projects. Exceptions are listed one by one in `tools/checks/allowed.txt`. |

Before a push: `git config core.hooksPath tools/checks` once, with the names of private projects in `output/private-words.txt`.
Nothing is sent when the check finds something.

Not in here: the browser tests in `tests/e2e` (they need the app running with a database; start them by hand), and the tests
marked `real_data`, which read the owner's own database and only run on the owner's computer.

The owner's own copy holds names of private projects on purpose and is never pushed as it is. There, `output/private-copy.txt`
tells the test command so; the guard before a push does not look at that file and still stops everything private.

There are no accepted failures. `test_api_routing.py::test_api_projects_returns_json_while_web_dist_exists` needs the built screen: run
`npm run build` in `web` before the back-end tests.
