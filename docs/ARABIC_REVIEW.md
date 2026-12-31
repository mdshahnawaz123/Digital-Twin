# Arabic: for the native reviewer of ArchiTwin Hub and the account website

All Arabic was written without a native speaker. Nothing here is approved yet.

Make the lists: `python tools/arabic_review.py hub arabic-hub.csv` and `python tools/arabic_review.py account arabic-account.csv` (open in
Excel; the newest first). For each line write "yes", or a better Arabic text. `{0}`, `{1}`, `{name}` stand for a figure, a date or a name: keep them.
The list of ArchiTwin Concept is made in its own repository.

## Please look at these first
1. **Deleting an account**: is it clear that it cannot be undone, what other people lose, and that the ZIP must be downloaded before? The person
   types `حذف` (or `DELETE`): is this the word you would expect?
2. **Subscription states**: active, ends on, payment failed, paused, ended, and "you can delete the account after the subscription has ended".
3. **Privacy page**: both languages must say the same. Do not change the meaning in one language only; changes go through the legal check.
4. One word for one thing in both apps and on the website: account, subscription, credit, project, model, link, trash.
