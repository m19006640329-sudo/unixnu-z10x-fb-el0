#!/usr/bin/env python3
"""Stage the EL0 framebuffer client into a copy of the raw APFS Data seed.

  stage_seed.py --seed owner-data-32.cdr --out fbel0-data.cdr --bin fbel0 --plist org.unixnu.fbel0.plist

macOS only: the seed is a raw APFS container image (NXSB at offset 0x20), mounted with hdiutil,
edited, detached. Writes the paths the kernel's gpu-addon=1 union mount expects:

  /private/var/ngpu/bin/fbel0                        -> program of the launchd job
  /private/var/ngpu/daemons/org.unixnu.fbel0.plist   -> union-mounted over /System/Library/LaunchDaemons
"""
import argparse
import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PAGE = 4096


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=Path, required=True, help='raw APFS Data seed')
    parser.add_argument('--out', type=Path, required=True, help='staged output seed (must not exist)')
    parser.add_argument('--bin', type=Path, required=True, help='signed fbel0 executable')
    parser.add_argument('--plist', type=Path, required=True, help='launchd job plist')
    args = parser.parse_args()

    if args.out.exists():
        sys.exit('Refuse to overwrite ' + str(args.out))
    blob_head = args.seed.read_bytes()[:36]
    if blob_head[:8] == b'DBRDISK1':
        sys.exit('The seed is a packed DBRDISK1 image; unpack it to a raw APFS image first')
    if blob_head[32:36] != b'NXSB':
        sys.exit('The seed is not a raw APFS container (no NXSB at 0x20)')
    if args.seed.stat().st_size % PAGE:
        sys.exit('The seed size is not page aligned')

    args.out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(args.seed, args.out)

    mount = Path(tempfile.mkdtemp(prefix='fbel0-seed-'))
    try:
        attached = plistlib.loads(subprocess.check_output([
            'hdiutil', 'attach', '-imagekey', 'diskimage-class=CRawDiskImage', '-nobrowse',
            '-owners', 'off', '-mountpoint', str(mount), '-plist', str(args.out)]))
        device = attached['system-entities'][0]['dev-entry']
        try:
            if not (mount / 'mobile').is_dir():
                sys.exit('The Data seed has no /mobile; wrong base image?')
            bin_dir = mount / 'ngpu/bin'
            daemon_dir = mount / 'ngpu/daemons'
            for directory in (mount / 'ngpu', bin_dir, daemon_dir):
                if directory.exists():
                    shutil.rmtree(directory)
                directory.mkdir(parents=True)
                os.chmod(directory, 0o755)
            shutil.copyfile(args.bin, bin_dir / 'fbel0')
            os.chmod(bin_dir / 'fbel0', 0o755)
            shutil.copyfile(args.plist, daemon_dir / args.plist.name)
            os.chmod(daemon_dir / args.plist.name, 0o644)
            staged = sorted(str(p.relative_to(mount)) for p in (bin_dir / 'fbel0', daemon_dir / args.plist.name))
            print('staged', staged)
        finally:
            subprocess.run(['hdiutil', 'detach', device], check=True)
    finally:
        shutil.rmtree(mount, ignore_errors=True)

    report = {
        'base_sha256': sha256(args.seed),
        'output_sha256': sha256(args.out),
        'output_bytes': args.out.stat().st_size,
        'binary_sha256': sha256(args.bin),
        'binary_cdhash': os.environ.get('FBEL0_CDHASH', ''),
        'plist_sha256': sha256(args.plist),
        'staged': staged,
    }
    args.out.with_suffix('.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
