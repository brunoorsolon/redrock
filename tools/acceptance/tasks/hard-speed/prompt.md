The functions in `feed/` give the right results, but they are far too slow for the amounts of data they get now. `README.md` says how large the input is and how long each function may take.

Make every function fast enough without changing anything a caller can see: results, their order, the very same objects where the present code returns the objects it was given, exceptions, and arguments that stay unmodified. The present code is the specification, with all its peculiarities, also where a comment or a name suggests something else. Python 3 standard library only; keep the names, the arguments and the files. Do not change `README.md` or the existing tests; add your own in a new file `tests/test_speed.py`. It is a good idea to keep a copy of the present functions there and to compare results on many small random inputs.

`python3 -m pytest -q` must pass at the end, in less than 60 seconds. Hidden tests compare every function with the present one and measure the time on ordinary input and on the worst input of the sizes in the README. Finish with `NOTES.md`: how each function works now, and anything you left out.

You have a budget of 150,000 tokens for all your replies together, reasoning included. When it is used up you are stopped, and the files are graded as they are then. So have something that works in place early, and save each improvement.
