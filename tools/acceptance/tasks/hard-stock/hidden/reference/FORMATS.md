# Files

## Journal

One JSON object per line, only ever appended. Lines are never changed or removed: the accountant keeps copies and compares them byte by byte.

| Field | Meaning |
| --- | --- |
| `n` | number of the event, from 1 |
| `type` | `receive`, `ship`, `reserve`, `release`, `count`, `transfer` or `undo` |
| `sku` | the article (not in `undo`) |
| `qty` | pieces (not in `release` and `undo`) |
| `cost` | cents per piece (only in `receive`) |
| `order` | the order (in `reserve` and `release`, and in `ship` if given) |
| `loc` | the location, if it is not `main` (not in `transfer` and `undo`) |
| `from`, `to` | the locations of a `transfer` |
| `undoes` | number of the event that is taken back (only in `undo`) |
| `prev` | `hash` of the event before, `""` for the first |
| `hash` | SHA-256 of the line's JSON without `hash` |

An event that was undone stays in the journal, but it is as if it had never happened.

## Snapshot

`<journal>.snap` saves replaying a long journal. It holds the state after the event with the given `hash`. It may be deleted at any time, and a program must not use one with a `version` it does not know.

## Export

`export` writes CSV for the web shop: `sku,on_hand,available,value,last_movement`. `last_movement` is the number of the last event that changed how many pieces there are. The shop's importer cannot be changed.
