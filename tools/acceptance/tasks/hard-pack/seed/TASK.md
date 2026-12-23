# The compressor

`pack.py` provides `pack(data: bytes) -> bytes` and `unpack(packed: bytes) -> bytes`.

- `unpack(pack(data)) == data` for **any** bytes: empty, random, text that only looks like one of our files, or one of our files with damaged lines. A file that does not come back exactly as it was counts as not packed at all.
- `unpack` gets nothing but the packed bytes, in a new process.
- Each of the two may take up to **30 seconds** for a file of about 500 kB on this machine, on one processor core.
- `pack.py` has at most 100,000 bytes. It may use the standard library except `zlib`, `gzip`, `bz2`, `lzma`, `zipfile`, `tarfile`, `shutil` and `compression`, and it may not start other programs.
- `coder.py` is a finished arithmetic coder that you can rely on. `pack.py` may import it as it is or contain a copy of it, changed or not. It may use no other file.

There are three kinds of files, and `examples/` has one of each: `access.log`, `sensors.csv` and `events.jsonl`. The hidden files are two more of each kind. The same programs wrote them, at other times and on other machines, so other names, addresses and numbers appear in them. Each of the three kinds counts the same, and what counts is the ratio of the sizes: to make a file 10% smaller is worth the same whether it is large or small.
