#!/usr/bin/python3
"""Read the battery report of the verified 260d:1074 Compx receiver."""
import argparse
from dataclasses import dataclass
import fcntl
import glob
import math
import os
from pathlib import Path
import select
import time

import mouse_i18n
from mouse_i18n import t

VID, PID = 0x260D, 0x1074
REPORT_SIZE = 17
HIDIOCSFEATURE = (3 << 30) | (REPORT_SIZE << 16) | (0x48 << 8) | 0x06


class BatteryError(Exception):
    """Device unavailable, inaccessible, or returning no valid battery report."""


@dataclass(frozen=True)
class BatteryReading:
    percent: int
    wired: bool
    millivolts: int
    status: int
    raw: bytes


def battery_hidraw():
    """Discover the vendor collection anew, including after USB reconnection."""
    for node in sorted(glob.glob('/sys/class/hidraw/hidraw*')):
        device = Path(node) / 'device'
        if f'{VID:04X}:{PID:04X}' not in device.resolve().name.upper():
            continue
        try:
            desc = (device / 'report_descriptor').read_bytes()
        except OSError:
            continue
        if b'\x06\x02\xff' in desc and b'\x85\x08' in desc:
            return '/dev/' + Path(node).name
    return None


def make_request():
    packet = bytearray(REPORT_SIZE)
    packet[0:2] = b'\x08\x04'
    packet[-1] = (0x55 - sum(packet)) & 0xff
    return bytes(packet)


def parse(reply):
    """Only accept the complete, checksummed format verified on this receiver."""
    if len(reply) != REPORT_SIZE:
        raise ValueError(t('bad_length', size=len(reply), expected=REPORT_SIZE))
    if reply[0] not in (8, 9) or reply[1] != 4:
        raise ValueError(t('not_battery'))
    if sum(reply) & 0xff != 0x55:
        raise ValueError(t('bad_checksum'))
    if reply[6] > 100:
        raise ValueError(t('bad_percent', value=reply[6]))
    return BatteryReading(reply[6], bool(reply[7]), reply[8] | reply[9] << 8,
                          reply[5], bytes(reply))


def query_battery(node=None, timeout=2.0):
    node = node or battery_hidraw()
    if not node:
        raise BatteryError(t('no_receiver'))
    try:
        fd = os.open(node, os.O_RDWR | os.O_NONBLOCK)
        try:
            fcntl.ioctl(fd, HIDIOCSFEATURE, make_request())
            deadline = time.monotonic() + timeout
            invalid = None
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                ready, _, _ = select.select([fd], [], [], remaining)
                if not ready:
                    break
                try:
                    data = os.read(fd, 64)
                except BlockingIOError:
                    continue
                if not data:
                    raise BatteryError(t('disconnected'))
                if len(data) < 2 or data[0] not in (8, 9) or data[1] != 4:
                    continue
                try:
                    return parse(data)
                except ValueError as exc:
                    invalid = str(exc)
            raise BatteryError(invalid or t('no_reply'))
        finally:
            os.close(fd)
    except PermissionError as exc:
        raise BatteryError(t('no_permission')) from exc
    except OSError as exc:
        raise BatteryError(t('read_error', error=exc.strerror or exc)) from exc


def describe(reading):
    parts = [t('cable') if reading.wired else '2.4 GHz', 'checksum OK']
    if reading.millivolts:
        parts.append(f'{reading.millivolts} mV')
    return t('battery', percent=mouse_i18n.percent(reading.percent), details=', '.join(parts))


def main():
    mouse_i18n.tolerate_limited_terminals()
    parser = argparse.ArgumentParser(description=t('cli_description'))
    parser.add_argument('--watch', nargs='?', const=5.0, type=float,
                        help=t('help_watch'))
    parser.add_argument('--raw', action='store_true', help=t('help_raw'))
    mouse_i18n.add_arguments(parser)
    args = parser.parse_args()
    mouse_i18n.handle_arguments(parser, args)
    if args.watch is not None and (not math.isfinite(args.watch) or args.watch < 1):
        parser.error(t('watch_min'))
    try:
        while True:
            try:
                reading = query_battery()
                print(describe(reading), flush=True)
                if args.raw:
                    print('raw:', reading.raw.hex(' '), flush=True)
            except BatteryError as exc:
                print(str(exc), flush=True)
                if args.watch is None:
                    return 1
            if args.watch is None:
                return 0
            time.sleep(args.watch)
    except KeyboardInterrupt:
        return 0


if __name__ == '__main__':
    raise SystemExit(main())
