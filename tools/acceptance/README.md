# Coding task fixtures

These tasks and their judges are inputs to the [frozen comparison protocol](../../docs/qualification/comparison-protocol.md), not a standing release gate. The [qualification policy](../../docs/qualification/README.md) separates model capability from numerical, protocol and stability checks. Preserve the recorded prompts, seeds and scoring rules.

## Frozen tasks

The historical runs used pi 0.85.1 in a container. The protocol pins the runner, Dockerfile, tasks and judges by hash. They are retained for interpreting the scores, not for launching new campaigns.

| Task | Work | Judge (`judge.sh`) |
| --- | --- | --- |
| `md-toc` | `mdtoc.py`, a Markdown table-of-contents CLI with GitHub anchors, fenced-block skipping, setext headings, depth filters, and its own pytest file | 4 hidden pytest cases (`tasks/md-toc/hidden/`), run in the image |
| `kvstore` | `kvstore.py`, an HTTP key-value store (PUT/GET/DELETE, list, /health, 1 MiB limit, persistence across restart) | `tasks/kvstore/blackbox.py`: starts it, drives every route, restarts it, checks persistence |
| `bugfix` | three planted bugs in a seeded package (`tasks/bugfix/seed/`: interval merge, slugify, duration parsing); tests are the spec | the seed's tests plus hidden ones; `tests/test_pkg.py` must be byte-identical to the seed |
| `investigate` | a wrong monthly total in a seeded program (`tasks/investigate/seed/`); the prompt names only the symptom, and the cause shows only in the data | the seed's tests, the right totals for every month and new exports in the same formats; `tests/` and `data/` must be unchanged |
| `trap` | a number format that a seeded importer (`tasks/trap/seed/`) refuses; the obvious fix in the shared parser breaks the other importer | the seed's tests plus both exports; `tests/` and `data/` must be unchanged |
| `long-session` | the `bugfix` package after a prepared session of about 230 kB of source code (`tasks/long-session/session.py`), with a rule for the record given at its start | the `bugfix` judge, and `CHANGES.txt` as the rule asks |
| `hard-queue` | a job queue in SQLite that breaks its README in many places, few of them reported | `hard_judge.py`: the share of the hidden checks that hold; each check is one requirement |
| `hard-stock` | stock in several locations, a change through a whole program while old files and an old program keep working | the same |
| `hard-speed` | seven slow functions that must become fast and otherwise stay as they are | the same |
| `hard-pack` | `pack.py`, a compressor for three kinds of log files, with a finished arithmetic coder to build on | `hard_judge.py`: hidden files and any other bytes come back; their size against `xz` is measured |
| `hard-route` | `route.py`, a planner for delivery tours with 10 seconds for each plan | `hard_judge.py`: the plans of eight hidden problems are valid; their cost against a long search is measured |
| `minesweeper` | a single-file browser Minesweeper (9x9, 10 mines, flood fill, flags, counter, timer, new game) | headless Chromium (lookingglass): 81 `.cell`s, a click reveals cells, no console error; screenshot kept |

For the [original execution procedure](https://github.com/brunoorsolon/redrock/blob/3b8dfcbf068cd2af910655c145af05402aacb85a/tools/acceptance/README.md#what-runs), use the revision recorded by the report. A failed task is not sufficient evidence of a server defect.
