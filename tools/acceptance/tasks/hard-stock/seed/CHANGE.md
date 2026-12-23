# Stock in more than one location

We are opening a second warehouse, and more will follow. The program must know where the pieces are.

## Locations

1. A location is a name of 1 to 20 characters: the letters `a` to `z`, digits and `-`, and it does not start with `-`. Case does not matter: `Berlin` and `berlin` are the same place, and the program always writes the name in lower case. Any other name is an error. There is no list of locations; a location exists once it is used.
2. `receive`, `ship`, `reserve`, `release` and `count` get the option `--location NAME`. Without it they mean `main`. Everything there is today is in `main`.
3. Each location stands on its own: `ship`, `reserve`, `release` and `count` see only the pieces and the reservations of their location. An order may have reservations for the same article in several locations.

## Transfer

4. `transfer SKU QTY FROM TO` moves pieces. It can move only pieces that are available in `FROM` (not reserved). `FROM` and `TO` must differ. It prints `ok` like the other commands.
5. A transfer is one event, and one `undo` takes all of it back.
6. Pieces keep their cost and their age when they move. What was received first is still used first in the new location, also before pieces that came to that location earlier but were received later. The total value never changes through a transfer. A `count` that finds more pieces than there were adds them as pieces received at that moment, at the cost of the most recently received pieces of that location, or at 0 if it has none.

## Output

7. `show SKU` prints the same first line as today, with the totals of all locations. If the article has pieces or reservations anywhere but in `main`, one line per location that has pieces or reservations follows, in alphabetical order: two spaces, the location, `: ` and the same words as in the first line, for example `  berlin: 3 on hand, 1 reserved, 2 available`.
8. `value` and `low` go by the totals of all locations. With `--location NAME` they go by that location only. `low` without the option prints exactly what it prints today, whatever was moved around. With the option it goes through the same articles, so an article that was never in that location has 0 there.
9. `history SKU` adds ` in NAME` at the end of an event that is not in `main`, before ` (undone)`. A transfer is written as `#7 transfer 2 from main to berlin`.
10. `export` without options stays exactly as it is, because the shop reads it: the same columns and rows, with the totals. A transfer changes no total, so it is not a movement there. `export --by-location` writes `sku,location,on_hand,available,value` instead, with one row per article and location that has pieces or reservations, sorted by article and then location.
11. `import FILE` reads the result of a stock count. The file may now have a column `location`, anywhere in the header; an empty field or a missing column means `main`. A row counts one article in one location only. As today, nothing is imported if any row is wrong.

## Files

12. Old journals must keep working, without any conversion step, and their lines must stay as they are.
13. For some weeks, until the first transfer, one office will still use the old program on the same journal, for articles that are in `main` only, while the new program already uses other locations for other articles. So an event that concerns only `main` must be written exactly as today, byte for byte, without any new field. Other events get the field `loc` with the name of the location, after all fields that are there today and before `prev`. A transfer has the fields `n`, `type`, `sku`, `qty`, `from`, `to`, `prev`, `hash`, in this order.
14. A snapshot written by the old program can lie next to the journal. The new program must give the right answers with it, and the old program must not trip over a snapshot of the new one.
15. `audit` checks journals that contain old and new events.
