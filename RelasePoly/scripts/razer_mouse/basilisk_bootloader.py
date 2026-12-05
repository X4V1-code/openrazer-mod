"""Linux HID transport for the wired Basilisk V3 Pro 35K 3.00.01 updater."""
import errno
import fcntl
import hashlib
import os
from functools import reduce
from operator import xor
from pathlib import Path
import struct
import time


IMAGE_START = 0x27000
IMAGE_SIZE = 175288
IMAGE_SHA256 = '60fa559631353b0625f6a4fcbfb29b2efcad2898b4dae68ff5fd268a0afba8e5'
USB = Path('/sys/bus/usb/devices')
HID = Path('/sys/class/hidraw')
REPORT_SIZE = 91  # includes the unnumbered HID report ID


def check_image(start, image):
    if (start != IMAGE_START or len(image) != IMAGE_SIZE
            or hashlib.sha256(image).hexdigest() != IMAGE_SHA256):
        raise ValueError('Image differs from the inspected wired 3.00.01 payload')


class Reports:
    def __init__(self, device):
        self.device = device

    def send(self, group, command, size, args=b''):
        frame = bytearray(REPORT_SIZE)
        frame[6:9] = bytes((size, group, command))
        frame[9:9 + len(args)] = args
        frame[89] = reduce(xor, frame[3:89], 0)
        fcntl.ioctl(self.device, 0xc05b4806, frame)  # HIDIOCSFEATURE(91)

    def command(self, command, size, args=b'', timeout=2):
        self.send(0x10, command, size, args)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            time.sleep(.003)
            reply = bytearray(REPORT_SIZE)
            count = fcntl.ioctl(self.device, 0xc05b4807, reply)  # HIDIOCGFEATURE(91)
            if count != REPORT_SIZE:
                raise ValueError(f'Short bootloader response ({count} bytes)')
            if reply[7:9] != bytes((0x10, command)) or reply[1] in (0, 1):
                continue
            if reply[1] != 2:
                raise ValueError(f'Bootloader command {command:#x} returned status {reply[1]}')
            return reply[9:89]
        raise TimeoutError(f'Bootloader command {command:#x} timed out')


def read_block(reports, address, length):
    header = struct.pack('>BI', length, address)
    reply = reports.command(0x83, 5, header)
    if reply[:5] != header:
        raise ValueError(f'Unexpected readback address or length at {address:#x}')
    return reply[5:5 + length]


def program(reports, start, image):
    check_image(start, image)
    if reports.command(0x80, 9)[7:9] != b'\x00\xcc':
        raise ValueError('Bootloader identity does not match the wired Basilisk')
    # Exercise the complete readback path before authorizing an erase.
    read_block(reports, start, 64)
    read_block(reports, start + len(image) - 56, 56)
    print('Erasing wired mouse application region', flush=True)
    reports.command(0x01, 8, struct.pack('>II', start, start + len(image)), timeout=20)
    print('Writing firmware', flush=True)
    for offset in range(0, len(image), 64):
        block = image[offset:offset + 64]
        header = struct.pack('>BI', len(block), start + offset)
        # FWUpdaterDLL uses a literal data_size of 8 even for a 64-byte write.
        reports.command(0x02, 8, header + block)
    print('Checking every byte against the updater image', flush=True)
    for offset in range(0, len(image), 64):
        block = image[offset:offset + 64]
        if read_block(reports, start + offset, len(block)) != block:
            raise ValueError(f'Firmware verification failed at {start + offset:#x}')


def hid_device(port, pid):
    for entry in HID.glob('hidraw*'):
        hid = (entry / 'device').resolve()
        if hid.parent.parent != port or not hid.name.startswith(f'0003:1532:{pid}.'):
            continue
        if pid == '00CC' and (hid.parent / 'bInterfaceNumber').read_text().strip() != '00':
            continue
        desc = (hid / 'report_descriptor').read_bytes()
        if b'\x95\x5a' in desc or b'\x96\x5a\x00' in desc:
            return Path('/dev') / entry.name
    return None


def wait_for(find):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            result = find()
            if result:
                return result
        except FileNotFoundError:
            pass  # USB registration can briefly precede HID registration
        time.sleep(.1)
    raise TimeoutError('Timed out waiting for the mouse to reconnect')


def mode_change(reports, group, command, args):
    try:
        reports.send(group, command, len(args), args)
    except OSError as exc:
        if exc.errno not in (errno.ENODEV, errno.EPIPE, errno.ETIMEDOUT):
            raise
    # The caller confirms completion by waiting for re-enumeration on the same port.


def flash(start, image, boot_port=None):
    check_image(start, image)
    target_pid = '110e' if boot_port else '00cc'
    ports = [p.resolve() for p in USB.iterdir() if (p / 'idVendor').is_file()
             and (p / 'idVendor').read_text().strip() == '1532'
             and (p / 'idProduct').read_text().strip() == target_pid
             and (boot_port is None or p.name == boot_port)]
    if len(ports) != 1:
        raise ValueError(f'Expected one matching USB device in mode {target_pid}')
    port = ports[0]
    # The USB controller directory survives re-enumeration. Serialize cooperating writers.
    lock = os.open(port.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(f'Wired mouse on USB port {port.name}', flush=True)
        if boot_port is None:
            path = wait_for(lambda: hid_device(port, '00CC'))
            with path.open('r+b', buffering=0) as device:
                mode_change(Reports(device), 0, 4, b'\x01\x00')
        path = wait_for(lambda: hid_device(port, '110E'))
        with path.open('r+b', buffering=0) as device:
            reports = Reports(device)
            try:
                program(reports, start, image)
            except (OSError, ValueError, KeyboardInterrupt) as exc:
                raise ValueError(f'{exc}. If the mouse remains in bootloader mode, '
                                 f'retry with --retry-wired-port {port.name}') from exc
            mode_change(reports, 0x10, 5, b'')
        wait_for(lambda: hid_device(port, '00CC'))

        def running_version():
            for version in port.glob('*/0003:1532:00CC.*/firmware_version'):
                value = version.read_text().strip()
                if value:
                    return value
        version = wait_for(running_version)
        if version.lstrip('v').split('.')[:2] not in (['3', '0'], ['3', '00']):
            raise ValueError(f'Readback passed, but the rebooted mouse reports {version}')
        print(f'Firmware verified and mouse reconnected, OpenRazer reports {version}')
    finally:
        os.close(lock)
