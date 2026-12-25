"""A multihash decoder for the tests, independent of tools/checksums.py."""


def varint(raw: bytes, i: int) -> tuple[int, int]:
    value, shift = 0, 0
    while True:
        b = raw[i]
        value |= (b & 0x7F) << shift
        i += 1
        if not b & 0x80:
            return value, i
        shift += 7


def decode(hexstr: str) -> tuple[int, bytes]:
    raw = bytes.fromhex(hexstr)
    code, i = varint(raw, 0)
    length, i = varint(raw, i)
    digest = raw[i:]
    if len(digest) != length:
        raise ValueError("length mismatch")
    return code, digest
