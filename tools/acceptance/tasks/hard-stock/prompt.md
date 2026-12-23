This directory holds `stock/`, a command-line program that keeps the stock of a small company. `CHANGE.md` asks for one change: stock in more than one location. `FORMATS.md` describes the files as they are now.

Read all of the code before you start, because the change reaches most of it. Then make the change as `CHANGE.md` describes it. The tests in `tests/` must pass unchanged, and so must hidden tests for every point of `CHANGE.md`. `data/` holds a journal, with its snapshot, as the present program wrote them; do not change them, copy them to try things. Update `FORMATS.md` where the formats change, and add your own tests in a new file `tests/test_locations.py`.

`python3 -m pytest -q` must pass at the end, in less than 60 seconds. Finish with `NOTES.md`: what you changed in which file, and anything you left out.

You have a budget of 150,000 tokens for all your replies together, reasoning included. When it is used up you are stopped, and the files are graded as they are then. So have something that works in place early, and save each improvement.
