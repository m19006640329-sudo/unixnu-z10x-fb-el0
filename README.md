# unixnu-z10x-fb-el0

Minimal **EL0 IOKit client** for the UniXNU z10x iPadOS 17.7.11 (21H461) framebuffer bring-up.

Kernel-side probes (v87–v92) already proved, from the kernel: service publish → `newUserClient` →
`clientMemoryForType` → the genuine `is_io_connect_map_memory_into_task` MIG handler → a real user-VA
mapping → writable → visible pixels. The only step that stayed unproven was the one a real userspace
process must initiate: `IOConnectMapMemory` from EL0.

This repository builds that process and stages it into the Data seed:

- `client/fbel0.cpp` — `IOServiceOpen("IOMobileFramebuffer")` → `IOConnectMapMemory64(type 0)` →
  writes a magenta 200×200 rectangle at (400,200) and refreshes it every 2 s.
- `launchd/org.unixnu.fbel0.plist` — root launchd job, `RunAtLoad`.
- `staging/stage_seed.py` — mounts the raw APFS Data seed with `hdiutil`, writes
  `/private/var/ngpu/bin/fbel0` and `/private/var/ngpu/daemons/org.unixnu.fbel0.plist`, repacks.
- `staging/trust_append.py` — adds the binary's CDHash to the owner trust bundle (pure Python, runs
  on Linux/WSL; the original Apple modules stay byte for byte).

The kernel boot-arg `gpu-addon=1` union-mounts `/private/var/ngpu/daemons` over
`/System/Library/LaunchDaemons`, which is how launchd picks the job up.

## Why macOS

Only two steps need macOS: the iPhoneOS SDK / `codesign`, and `hdiutil` for the APFS seed.
Everything else (kernel build, QEMU run, gdb counter read, screendump check) stays on Linux/WSL.

`.github/workflows/build.yml` runs those steps on a `macos-14` runner and uploads:

| artifact | purpose |
|---|---|
| `fbel0` | signed arm64 client |
| `fbel0-data.cdr` | Data seed with the client + job staged |
| `cdhash.txt` | CDHash for the owner trust bundle |

## Local verification loop

```bash
# 1. build (GitHub Actions, macOS runner)
gh workflow run build-el0-fb-client
gh run download --name el0-fb-client --dir out

# 2. owner trust bundle (WSL) and run the kernel with the staged seed
python3 staging/trust_append.py \
  --original "$TREE/build/original-static-system-trust/original-static-system.bundle" \
  --cdhash "$(cat out/cdhash.txt)" --out /tmp/fbel0-owner-trust.bundle

# 3. boot with gpu-addon=1, the staged seed and the extended trust cache; then read
#    native_framebuffer_open_pids / native_framebuffer_mem_calls and screendump for magenta.
```

Expected evidence: `FBEL0: RESULT map-ok ...` on the UART console, a new PID in
`native_framebuffer_open_pids`, `native_framebuffer_mem_calls` incremented by the EL0 call, and a
magenta rectangle in the screendump.

The Data seed is distributed as the `seed-v1` release asset, not committed to Git.
