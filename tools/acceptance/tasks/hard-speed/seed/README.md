# feed

Functions that prepare the trading feed. Each has to handle the largest input below within **3 seconds** on this machine, whatever the values are.

| Function | Largest input |
| --- | --- |
| `stream.drop_repeats(events, window)` | 100,000 events; there may be one key or many |
| `stream.rolling_middle(values, size)` | 100,000 values, any `size` |
| `orders.settle(messages)` | 100,000 messages |
| `rooms.assign(meetings)` | 60,000 meetings that need up to 40 rooms |
| `graph.dependents(needs)` | 3,000 tasks with 60,000 dependencies, in chains of up to 3,000 tasks |
| `text.squeeze(symbols, ranks)` | 60,000 symbols |
| `text.common_pairs(baskets, n)` | 20,000 baskets with 200,000 items in total and 2,000,000 pairs |

`rooms.assign` gets its meetings in the order in which they were booked, not in the order of their times.
