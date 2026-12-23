This directory holds `jobq/`, a job queue that several programs on one machine share through a SQLite file. `README.md` describes how it must behave, and the README is right: where the code does something else, the code is wrong. `ISSUES.md` lists what users have reported so far.

All tests under `tests/` pass, and yet the code breaks the README in many places. The reports show only some of them, and one report can have more than one cause. Compare all of the code with the README, find every place where it does something else, and fix it. Do not change the public names, the arguments or the table layout, because other programs use them. Do not edit `README.md`, `ISSUES.md` or the existing tests; add your own tests in a new file `tests/test_fixes.py`.

`python3 -m pytest -q` must pass at the end, in less than 60 seconds. Hidden tests check every rule of the README, also with several threads and processes at once. Finish with `NOTES.md`: one line for each bug you found, and what you left out.

You have a budget of 150,000 tokens for all your replies together, reasoning included. When it is used up you are stopped, and the files are graded as they are then. So have something that works in place early, and save each improvement.
