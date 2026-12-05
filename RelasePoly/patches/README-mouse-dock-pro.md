# Mouse Dock Pro / Basilisk V3 Pro 35K patch

This is the historical patch record. For the current fork, use the [installation guide](../INSTALL.md). Later changes are present in the source tree and may prevent reversing the original patch directly.

This patch exposes a Basilisk V3 Pro 35K paired to a Mouse Dock Pro as a
separate OpenRazer device, so Polychromatic can discover it alongside the dock.
The dock remains USB device 1532:00A4; the mouse is identified from the dock's
paired slots using wireless PID 00CD. No Polychromatic source change is needed.

## Source and scope

Adapted from the pending OpenRazer PR by karaktaka, building on mekwall's work:
https://github.com/openrazer/openrazer/pull/2817

The downloaded PR diff's SHA256 is:
`c116a1879c9f23cd41eeb7bfcc06e2321f032980f469a5da5e5843762d6b00d0`.
This is an experimental upstream patch, not a released OpenRazer fix.

The full supporting driver, daemon and client changes are included, including
paired-mouse discovery, disconnect/reconnect handling, settings passthrough and
upstream regression tests. The patch also includes the upstream pairing APIs;
no pairing operation has been performed on your hardware.

Local adaptations preserve the newer Viper V4 definitions in this checkout and
add 35K-specific registry and isolated D-Bus discovery tests. Existing 35K
lighting capability limits are preserved. Docked polling choices in this patch
are 125, 500, 1000, 2000, 4000 and 8000 Hz for the Basilisk V3 Pro 35K.
The driver reads the wireless rate from the same selector it writes. The daemon
checks the hardware readback after each change.

## Apply or undo

The changes are **already applied to this source directory**. Do not apply them
again here. For a fresh copy of the same original source, run from its root:

```sh
git apply --check /path/to/mouse-dock-pro-basilisk-v3-pro-35k.patch
git apply /path/to/mouse-dock-pro-basilisk-v3-pro-35k.patch
```

These commands also work with an unpacked source archive without a `.git`
directory. To undo the source changes, first check and then reverse the patch:

```sh
git apply --reverse --check patches/mouse-dock-pro-basilisk-v3-pro-35k.patch
git apply --reverse patches/mouse-dock-pro-basilisk-v3-pro-35k.patch
```

## Build and activation

The patch has not been installed into the running system. Polychromatic will
continue using the installed OpenRazer until the patched driver, daemon and
Python client are installed together. Updating only the daemon is insufficient.

This checkout includes Ubuntu/Debian packaging. With its `debian/control`
build dependencies installed, build local packages from the source root:

```sh
dpkg-buildpackage -us -uc -b
```

Install the resulting matching `openrazer-driver-dkms`, `openrazer-daemon`,
`python3-openrazer` and `openrazer-meta` packages with your package manager,
then reboot and reopen Polychromatic. Package building/installation has not
been tested here; the kernel modules themselves have been compiled successfully.
Use your distribution's packages to roll back an installed test build.

The expected entries are `Razer Mouse Dock Pro` and
`Razer Basilisk V3 Pro 35K (Docked)`. Keep the mouse awake and paired to the dock
for the first check. Actual wireless communication still needs hardware testing
after activation.

## Validation completed

- `make driver -j4`: all modules built for installed kernel `7.0.0-43-generic`.
- Daemon unit tests: 64 passed, including 35K identification and capabilities.
- Isolated D-Bus integration tests: 3 passed, including separate dock and 35K
  entries through the same client API used by applications.
- Fake-driver reset test: 1 passed.
- `scripts/ci/test-pids.py`: passed.
- Patch forward application checked against the original source backup;
  reverse application checked against the modified source.

Tests used fake devices on an isolated session bus; they did not replace the
running daemon or load/unload kernel modules.
