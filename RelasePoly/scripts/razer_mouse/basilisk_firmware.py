#!/usr/bin/env python3
"""Inspect a Basilisk V3 Pro 35K updater and optionally export its wired mouse image."""
import argparse
import io
from pathlib import Path
import struct
import zipfile


def read_int(stream):
    return struct.unpack('<I', stream.read(4))[0]


def read_string(stream, encoding):
    size = 0
    for shift in range(0, 35, 7):
        byte = stream.read(1)
        if not byte:
            raise ValueError('Truncated resource length')
        size |= (byte[0] & 127) << shift
        if byte[0] < 128:
            data = stream.read(size)
            if len(data) != size:
                raise ValueError('Truncated resource string')
            return data.decode(encoding)
    raise ValueError('Invalid resource length')


def read_resources(package):
    with zipfile.ZipFile(package) as archive:
        entry = archive.getinfo('DeviceUpdater.resources')
        if entry.file_size > 16 * 1024 * 1024:
            raise ValueError('Unexpected resource size')
        stream = io.BytesIO(archive.read(entry))
    if read_int(stream) != 0xbeefcace or read_int(stream) != 1:
        raise ValueError('Unknown resource file')
    stream.seek(read_int(stream), 1)
    version, count, types = struct.unpack('<III', stream.read(12))
    if version != 2 or types or count > 100000:
        raise ValueError('Unsupported resource table')
    stream.seek(((stream.tell() + 7) // 8) * 8 + count * 4)
    offsets = struct.unpack(f'<{count}I', stream.read(count * 4))
    data = read_int(stream)
    names = stream.tell()
    result = {}
    for offset in offsets:
        stream.seek(names + offset)
        name = read_string(stream, 'utf-16-le')
        stream.seek(data + read_int(stream))
        if stream.read(1) == b'\x01':
            if name in result:
                raise ValueError('Duplicate resource name')
            result[name] = read_string(stream, 'utf-8')
    return result


def wired_image(resources):
    if (resources['VID2'], resources['PID2'], resources['ProductName2']) != (
            '1532', '00CC', 'Basilisk V3 Pro 35K'):
        raise ValueError('Package does not identify the wired Basilisk V3 Pro 35K')
    prefix = 'Dev2FWLine'
    lines = {int(key[len(prefix):]): value for key, value in resources.items()
             if key.startswith(prefix) and key[len(prefix):].isdigit()}
    ordered = [lines[index] for index in range(len(lines))]
    if not ordered or ordered[-1] != ':00000001FF':
        raise ValueError('Missing Intel HEX end record')
    base = 0
    start = None
    image = bytearray()
    for index, line in enumerate(ordered):
        if not line.startswith(':'):
            raise ValueError(f'Invalid Intel HEX line {index}')
        record = bytes.fromhex(line[1:])
        if len(record) < 5 or len(record) != record[0] + 5 or sum(record) % 256:
            raise ValueError(f'Invalid Intel HEX length or checksum on line {index}')
        length, offset, kind = struct.unpack_from('>BHB', record)
        payload = record[4:-1]
        if kind == 0:
            address = base + offset
            if start is None:
                start = address
            if address != start + len(image):
                raise ValueError('Expected a contiguous wired mouse firmware image')
            image.extend(payload)
        elif kind == 4 and length == 2 and offset == 0:
            base = int.from_bytes(payload, 'big') << 16
        elif kind == 5 and length == 4 and offset == 0:
            continue  # Intel HEX entry point, separate from the flash contents
        elif kind != 1 or index != len(ordered) - 1:
            raise ValueError(f'Unexpected Intel HEX record on line {index}')
    if not image:
        raise ValueError('Empty wired firmware image')
    return ordered, start, image


def connected_wired_version():
    """Resolve all OpenRazer interfaces belonging to a single physical USB mouse."""
    devices = {}
    for hid in Path('/sys/bus/hid/devices').glob('0003:1532:00CC.*'):
        version_file = hid / 'firmware_version'
        if version_file.exists():
            usb = hid.resolve().parent.parent
            devices.setdefault(usb, set()).add(version_file.read_text().strip())
    if len(devices) != 1:
        raise ValueError('Expected one wired Basilisk with OpenRazer firmware information')
    versions = next(iter(devices.values()))
    if len(versions) != 1:
        raise ValueError('Mouse interfaces returned different firmware versions')
    return versions.pop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('updater', type=Path)
    export = parser.add_mutually_exclusive_group()
    export.add_argument('--export-wired-bin', type=Path, metavar='NEW_FILE')
    export.add_argument('--export-wired-hex', type=Path, metavar='NEW_FILE')
    export.add_argument('--flash-wired', action='store_true',
                        help='erase, write and verify the wired mouse using firmware 3.00.01')
    export.add_argument('--retry-wired-port', metavar='USB_PORT',
                        help='restart the same update on a mouse already in bootloader mode')
    parser.add_argument('--check-connected', action='store_true',
                        help='read the installed firmware from the wired mouse')
    args = parser.parse_args()
    try:
        resources = read_resources(args.updater)
        lines, start, image = wired_image(resources)
        if args.check_connected:
            print(f'Connected wired Basilisk firmware: {connected_wired_version()}')
        if args.flash_wired or args.retry_wired_port:
            from basilisk_bootloader import flash
            flash(start, image, args.retry_wired_port)
        if args.export_wired_bin:
            with args.export_wired_bin.open('xb') as output:
                output.write(image)
        if args.export_wired_hex:
            with args.export_wired_hex.open('x', encoding='ascii') as output:
                output.write('\n'.join(lines) + '\n')
    except (OSError, ValueError, KeyError, struct.error, zipfile.BadZipFile) as exc:
        parser.exit(1, f'{parser.prog}: {exc}\n')
    print(f"Wired Basilisk V3 Pro 35K (1532:00cc), firmware {resources['DevFWVer2']}")
    print(f'{len(lines)} Intel HEX records checked, {len(image)} firmware bytes at {start:#x}')


if __name__ == '__main__':
    main()
