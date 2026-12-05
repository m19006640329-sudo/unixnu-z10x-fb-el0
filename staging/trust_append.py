#!/usr/bin/env python3
"""Add the fbel0 CDHash to the owner trust bundle the boot loader already accepts.

  trust_append.py --original original-static-system.bundle --cdhash <40 hex> --out owner-trust.bundle

The bundle keeps the two original Apple modules byte for byte and gains exactly one owner module in
front of them, in the same version-2 format the DarwinBoot loader validates (ValidTrustCaches):
u32 count, count*u32 module offsets, then the modules. A module is u32 version=2, 16-byte UUID,
u32 entries, then per entry a 20-byte CDHash plus 4 flag bytes. Entries must be strictly ascending.

Pure Python, so it runs on the Linux/WSL side where the original bundle lives; only the Data seed
staging needs macOS.
"""
import argparse
import hashlib
import json
import struct
import uuid
from pathlib import Path


def parse_modules(bundle):
    count = struct.unpack_from('<I', bundle, 0)[0]
    if not 0 < count <= 128:
        raise SystemExit('Original bundle has an implausible module count')
    modules = []
    for index in range(count):
        start = struct.unpack_from('<I', bundle, 4 + 4 * index)[0]
        end = struct.unpack_from('<I', bundle, 8 + 4 * index)[0] if index + 1 < count else len(bundle)
        modules.append(bundle[start:end])
    return modules


def validate(bundle):
    """Mirror of DarwinBoot.c ValidTrustCaches, so a bad bundle fails here instead of at boot."""
    count = struct.unpack_from('<I', bundle, 0)[0]
    if not 0 < count <= 128:
        return False
    for index in range(count):
        start = struct.unpack_from('<I', bundle, 4 + 4 * index)[0]
        end = struct.unpack_from('<I', bundle, 8 + 4 * index)[0] if index + 1 < count else len(bundle)
        if start < 4 + 4 * count or start & 3 or end > len(bundle) or end - start < 24:
            return False
        if struct.unpack_from('<I', bundle, start)[0] != 2:
            return False
        entries = struct.unpack_from('<I', bundle, start + 20)[0]
        if end - start != 24 + entries * 24:
            return False
        for entry in range(entries):
            at = start + 24 + entry * 24
            if not 1 <= bundle[at + 20] <= 4:
                return False
            if entry and bundle[at - 24:at - 4] >= bundle[at:at + 20]:
                return False
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--original', type=Path, required=True)
    parser.add_argument('--cdhash', required=True, help='40 hex characters, from codesign -dvvv')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()

    cdhash = bytes.fromhex(args.cdhash.strip())
    if len(cdhash) != 20:
        raise SystemExit('CDHash must be 20 bytes (40 hex characters)')
    original = args.original.read_bytes()
    modules = parse_modules(original)

    identifier = uuid.uuid5(uuid.NAMESPACE_URL, 'org.unixnu.fbel0:' + cdhash.hex())
    own = struct.pack('<I16sI', 2, identifier.bytes, 1) + cdhash + bytes([2, 0, 0, 0])
    all_modules = [own, *modules]

    cursor, starts = 4 + 4 * len(all_modules), []
    for module in all_modules:
        starts.append(cursor)
        cursor += len(module)
    bundle = struct.pack('<%dI' % (1 + len(all_modules)), len(all_modules), *starts) + b''.join(all_modules)
    if not validate(bundle):
        raise SystemExit('The trust bundle would be refused by the boot loader')

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(bundle)
    report = {
        'bundle_sha256': hashlib.sha256(bundle).hexdigest(),
        'own_cdhash': cdhash.hex(),
        'original_sha256': hashlib.sha256(original).hexdigest(),
        'modules': len(all_modules),
        'original_unchanged': [m.hex() for m in modules] == [m.hex() for m in parse_modules(original)],
    }
    args.out.with_suffix('.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
