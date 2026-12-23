# Reports

1. **The nightly report was mailed twice.** It has a key, so that should be impossible. It happened again on the day we went from one worker program to four.
2. **One broken job never goes away.** Its handler crashes the whole program (a segmentation fault in a library). It has been tried 4,112 times since Friday.
3. **The hourly job moves.** It ran at 09:00:00 on Monday and at 09:04:37 on Friday.
4. **A few mails are missing after each deployment.** We call `stop()` on every worker first.
5. **The dashboard says 300 jobs are ready, but the workers are idle.**
