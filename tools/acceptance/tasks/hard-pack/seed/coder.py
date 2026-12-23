"""An arithmetic coder. It stores a symbol of probability size/total in -log2(size/total) bits, so what is left to do is to
predict well. The same calls with the same numbers must happen on both sides.

    e = Encoder()                          d = Decoder(packed)
    e.encode(start, size, total)           v = d.target(total)      # a number with start <= v < start + size: tells which symbol it is
    ...                                    d.consume(start, size, total)
    packed = e.finish()

A symbol owns the numbers start ... start + size - 1 out of total. They are whole numbers, 0 < size, start + size <= total <= 2**48,
and they may differ at every step."""
TOP, MASK = 1 << 56, (1 << 64) - 1


class Encoder:
    def __init__(self):
        self.low, self.range, self.out = 0, MASK, bytearray()

    def _add(self, n):
        self.low += n
        if self.low > MASK:
            self.low &= MASK
            i = len(self.out) - 1
            while self.out[i] == 255:
                self.out[i] = 0
                i -= 1
            self.out[i] += 1

    def encode(self, start, size, total):
        part = self.range // total
        self._add(start * part)
        self.range = size * part
        while self.range < TOP:
            self.out.append(self.low >> 56)
            self.low = self.low << 8 & MASK
            self.range <<= 8

    def finish(self):
        """The shortest end that still decodes; the decoder reads zeros after it."""
        for bits in range(56, -1, -8):
            up = -self.low % (1 << bits)
            if up < self.range:
                self._add(up)
                return bytes(self.out + self.low.to_bytes(8, "big")).rstrip(b"\0")


class Decoder:
    def __init__(self, data):
        self.data, self.at, self.range = data, 8, MASK
        self.code = int.from_bytes(data[:8].ljust(8, b"\0"), "big")

    def target(self, total):
        return min(self.code // (self.range // total), total - 1)

    def consume(self, start, size, total):
        part = self.range // total
        self.code -= start * part
        self.range = size * part
        while self.range < TOP:
            self.code = self.code << 8 | (self.data[self.at] if self.at < len(self.data) else 0)
            self.at += 1
            self.range <<= 8
