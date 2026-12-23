"""make_logs.py SEED FOLDER: writes one file of each kind and prints how many bytes of information each holds.

Every random choice adds its information (-log2 of its probability), so the sum is a size that no compressor beats on average."""
import json
import math
import pathlib
import random
import sys
import time


class Source:
    def __init__(self, seed):
        self.rng, self.bits = random.Random(seed), 0.0

    def pick(self, items, weights=None):
        weights = weights or [1] * len(items)
        i = self.rng.choices(range(len(items)), weights)[0]
        self.bits -= math.log2(weights[i] / sum(weights))
        return items[i]

    def below(self, n):
        self.bits += math.log2(n)
        return self.rng.randrange(n)

    def chance(self, p):
        hit = self.rng.random() < p
        self.bits -= math.log2(p if hit else 1 - p)
        return hit

    def wait(self, mean):
        """A geometric waiting time."""
        p, n = 1 / (mean + 1), 0
        while self.rng.random() >= p:
            n += 1
        self.bits -= math.log2(p) + n * math.log2(1 - p)
        return n

    def step(self, spread):
        """A whole number near 0, both signs alike."""
        n = self.wait(spread)
        return -n if n and self.chance(0.5) else n


ZIPF = [1 / (i + 1) for i in range(400)]


def access(s):
    """A web server's log: users who go through a shop."""
    ips = [f"{s.pick((10, 84, 91, 178, 212))}.{s.below(256)}.{s.below(256)}.{s.below(256)}" for _ in range(240)]
    agents = [f"Mozilla/5.0 ({s.pick(('X11; Linux x86_64', 'Windows NT 10.0; Win64; x64', 'Macintosh; Intel Mac OS X 10_15_7'))}) {s.pick(('Gecko/20100101 Firefox', 'AppleWebKit/537.36 Chrome'))}/{120 + s.below(24)}.0" for _ in range(25)]
    agent_of = {ip: s.pick(agents, ZIPF[:25]) for ip in ips}
    sizes = {i: 2000 + s.below(60000) for i in range(400)}
    clock, out, at = 1_790_000_000 + s.below(1000), [], {}
    for _ in range(3000):
        clock += s.wait(2)
        ip = s.pick(ips, ZIPF[:240])
        before = at.get(ip)
        page = s.pick(("list", "item", "cart", "image"), {None: (8, 2, 1, 1), "list": (2, 6, 1, 3), "item": (2, 2, 2, 8), "image": (2, 2, 1, 9), "cart": (4, 2, 3, 1)}[before and before[0]])
        if page == "list":
            n, path, size = s.below(20), None, None
            path, size = f"/shop/list?page={n + 1}", 14000 + 37 * n
        elif page == "cart":
            path, size = "/shop/cart", 900 + 61 * s.wait(3)
        else:
            n = before[1] if before and before[0] in ("item", "image") and page == "image" else s.pick(range(400), ZIPF)
            path, size = (f"/shop/item/{10000 + n * 7}", sizes[n] // 8) if page == "item" else (f"/static/img/{10000 + n * 7}.jpg", sizes[n])
        at[ip] = page, n if page in ("item", "image") else 0
        method = "POST" if page == "cart" and s.chance(0.5) else "GET"
        status = s.pick((200, 304, 404, 500), (90, 8, 1.5, 0.5))
        size = size if status == 200 else 0 if status == 304 else 162
        stamp = time.strftime("%d/%b/%Y:%H:%M:%S +0000", time.gmtime(clock))
        out.append(f'{ip} - - [{stamp}] "{method} {path} HTTP/1.1" {status} {size} "-" "{agent_of[ip]}"')
    return "\n".join(out) + "\n"


def sensors(s):
    """Readings of 12 sensors, one line for each minute."""
    values = [s.below(4000) for _ in range(12)]
    drift = [0] * 12
    clock, out = 1_790_000_000 // 60 * 60, ["time," + ",".join(f"s{i:02d}" for i in range(12)) + ",mean"]
    for _ in range(3000):
        clock += 60
        row = []
        for i in range(12):
            if s.chance(0.02):
                drift[i] = s.step(3)
            values[i] += drift[i] + s.step(0.7 if i < 6 else 4)
            row.append("" if s.chance(0.004) else f"{values[i] / 100:.2f}")
        there = [float(v) for v in row if v]
        out.append(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(clock)) + "," + ",".join(row) + f",{sum(there) / len(there):.3f}")
    return "\n".join(out) + "\n"


def events(s):
    """JSON events of services that call each other; begin and end share an id."""
    services = ["auth", "billing", "catalog", "mailer", "orders", "search"]
    hosts = [f"node-{s.below(90) + 10}" for _ in range(9)]
    seq, clock, running, out = dict.fromkeys(services, 1000), 1_790_000_000_000 + s.below(100000), [], []
    for _ in range(3600):
        clock += s.wait(40)
        if running and s.chance(0.5):
            i = min(s.wait(2), len(running) - 1)
            service, host, id, began = running.pop(i)
            ok = not s.chance(0.04)
            event = {"ts": clock, "level": "info" if ok else "error", "service": service, "host": host, "seq": seq[service], "msg": "request finished" if ok else "request failed", "trace": id, "ms": clock - began}
            if not ok:
                event["error"] = {"code": s.pick((502, 503, 504)), "retry": s.chance(0.5)}
        else:
            service, id = s.pick(services, (9, 2, 6, 1, 4, 7)), f"{s.below(1 << 48):012x}"
            host = hosts[(services.index(service) + (3 if s.chance(0.3) else 0)) % 9]
            event = {"ts": clock, "level": "info", "service": service, "host": host, "seq": seq[service], "msg": "request started", "trace": id, "user": 100000 + s.pick(range(400), ZIPF) * 13}
            running.append((service, host, id, clock))
        seq[service] += 1
        out.append(json.dumps(event, separators=(",", ":")))
    return "\n".join(out) + "\n"


KINDS = {"access.log": access, "sensors.csv": sensors, "events.jsonl": events}


def make(seed):
    """{name: (content, bytes of information)}"""
    out = {}
    for name, kind in KINDS.items():
        source = Source(f"{seed} {name}")
        content = kind(source).encode()
        out[name] = content, source.bits / 8
    return out


if __name__ == "__main__":
    for name, (content, least) in make(sys.argv[1]).items():
        (pathlib.Path(sys.argv[2]) / name).write_bytes(content)
        print(name, len(content), round(least))
