# Restore test record

Do a new one every three months and after every change of the backup scripts. Add a line at the top of the table.

| Date | What | Where the data came from | Result |
|---|---|---|---|
| 2026-12-25 | Real account, REA Spacio and Masterplan Twin images; full loss and restore; update and rollback | made-up test data | passed, details below |

## 2026-12-25

On a throwaway server in Docker, **not on the live server**. Three made-up people with credits and one subscription, 6 projects with
12 designs made by the plan generator.

| Check | Result |
|---|---|
| Full backup of all three services | 3 seconds, opened and counted |
| All data and containers deleted, empty start | 0 accounts |
| Restore of account, REA Spacio, Masterplan Twin | 17, 14 and 17 seconds |
| Accounts, credits, subscription, sign-ins | the same |
| Projects | the same, byte for byte |
| Gross area, net area, number of homes, IRR and profit of the 12 designs | the same (4 of the 12, all towers, have no IRR: they need a construction rate, before and after) |
| Update, then back to the version before, then forward again | worked; the same figures after going back |
| `recovery_test.sh` | 51 of 51 |

### Errors this test found in the new scripts, all corrected before they were used anywhere

1. REA Spacio answers only to its own address, and the new "does it answer" check used another one. Every update would have been undone.
2. The rollback script had a second copy of that check with the same error. Now there is one check.
3. One damaged project file stopped the backup of everybody. Now the backup goes on and names the file.

4. On a server without any nightly backup, the backup before an update was made and then reported as failed, so the update did not
   start. Found when the real update command was rehearsed on a copy of the live version.

### Not tested yet

- A backup of the **live** server, with real data. After approval: copy one, restore it on an empty server, count and compare.
- Masterplan Twin with a large real model (its database here was nearly empty; the quick test restores a small file).
- The real second place for the encrypted copies: it has not been chosen yet.
