#!/usr/bin/python3
"""A nonblocking GNOME AppIndicator for the Monster Pusat receiver."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import fcntl
import logging
import os
from pathlib import Path
import shutil
import subprocess
import time

import gi

gi.require_version('Gtk', '3.0')
gi.require_version('AyatanaAppIndicator3', '0.1')
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import AyatanaAppIndicator3, GdkPixbuf, GLib, Gtk
import mouse_i18n
from mouse_battery import BatteryError, query_battery
from mouse_i18n import t

POLL_SECONDS = 5
LOW_BATTERY = 20
ICON_DIR = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'mouse-battery' / 'v2'


def icon_svg(percent, wired=False):
    color = '#94a3b8' if percent is None else ('#38bdf8' if wired else
             '#f87171' if percent < LOW_BATTERY else '#fbbf24' if percent < 40 else '#4ade80')
    height = 0 if percent is None else round(38 * percent / 100, 1)
    bolt = '<path d="M35 31 26 44h7l-4 11 13-16h-8l5-8Z" fill="#f8fafc" stroke="#0f172a" stroke-width="1.5"/>' if wired else ''
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">
<defs><clipPath id="body"><rect x="14" y="3" width="36" height="58" rx="18"/></clipPath></defs>
<rect x="14" y="3" width="36" height="58" rx="18" fill="#1e293b"/>
<g clip-path="url(#body)"><rect x="14" y="{61-height}" width="36" height="{height}" fill="{color}"/></g>
<rect x="14" y="3" width="36" height="58" rx="18" fill="none" stroke="{color}" stroke-width="3"/>
<path d="M32 4v21M15 26h34" stroke="{color}" stroke-width="2"/>
<rect x="28" y="10" width="8" height="12" rx="4" fill="{color}"/>{bolt}</svg>'''


def icon_path_for(percent, wired):
    bucket = None if percent is None else max(0, min(100, percent))
    path = ICON_DIR / f'mouse-{bucket}-{int(wired)}.png'
    try:
        if not path.exists():
            ICON_DIR.mkdir(parents=True, exist_ok=True)
            loader = GdkPixbuf.PixbufLoader.new_with_type('svg')
            loader.write(icon_svg(bucket, wired).encode())
            loader.close()
            loader.get_pixbuf().savev(str(path), 'png', [], [])
        return str(path)
    except Exception:
        logging.exception('Could not create the mouse icon')
        return 'input-mouse-symbolic'


class MouseBatteryIndicator:
    def __init__(self):
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mouse-usb')
        self.busy = False
        self.closed = False
        self.last_reading = None
        self.last_success = None
        self.last_notify = None
        self.candidate = None
        self.confirm_source = None
        self.periodic_source = None
        self.indicator = AyatanaAppIndicator3.Indicator.new(
            'mouse-battery', 'input-mouse-symbolic',
            AyatanaAppIndicator3.IndicatorCategory.SYSTEM_SERVICES)
        self.indicator.set_status(AyatanaAppIndicator3.IndicatorStatus.ACTIVE)
        menu = Gtk.Menu()
        self.item = Gtk.MenuItem(label=f"Monster Pusat · {t('reading')}")
        self.connection = Gtk.MenuItem(label=t('searching'))
        self.updated = Gtk.MenuItem(label=t('no_measurement'))
        for item in (self.item, self.connection, self.updated):
            item.set_sensitive(False)
            menu.append(item)
        menu.append(Gtk.SeparatorMenuItem())
        self.refresh = Gtk.MenuItem(label=t('refresh'))
        self.refresh.connect('activate', self.on_manual_refresh)
        menu.append(self.refresh)
        self.quit_item = Gtk.MenuItem(label=t('quit'))
        self.quit_item.connect('activate', self.on_quit)
        menu.append(self.quit_item)
        menu.show_all()
        self.indicator.set_menu(menu)
        self.indicator.set_icon_full(icon_path_for(None, False), 'Monster Pusat')
        self.indicator.set_label('…', '')
        self.request_update()
        self.periodic_source = GLib.timeout_add_seconds(POLL_SECONDS, self.tick)

    def request_update(self):
        if self.closed or self.busy:
            return False
        self.busy = True
        self.refresh.set_sensitive(False)
        future = self.executor.submit(query_battery)
        future.add_done_callback(self._worker_done)
        return False  # idle/timeouts must not repeat this request

    def _worker_done(self, future):
        try:
            result, error = future.result(), None
        except BatteryError as exc:
            result, error = None, str(exc)
        except Exception:
            logging.exception('Unexpected battery read error')
            result, error = None, t('unexpected_error')
        if not self.closed:
            GLib.idle_add(self.apply_result, result, error)

    def apply_result(self, reading, error):
        if self.closed:
            return False
        self.busy = False
        self.refresh.set_sensitive(True)
        if error:
            self.candidate = None
            self.item.set_label(f"Monster Pusat · {t('no_data')}")
            self.connection.set_label(error)
            self.indicator.set_label('—', '')
            self.indicator.set_icon_full(icon_path_for(None, False), t('no_data'))
            self.updated.set_label(t('last_success', time=self.last_success)
                                   if self.last_success else t('no_measurement'))
            return False
        previous = self.last_reading
        # A fresh cable flag updates immediately; only percentage jumps within
        # the same connection mode need a confirmation read.
        switch = previous is not None and reading.wired != previous.wired
        suspect = (previous is not None and not switch and
                   abs(reading.percent - previous.percent) > 12)
        if suspect and self.candidate is None:
            self.candidate = reading
            self.connection.set_label(t('confirming'))
            self.confirm_source = GLib.timeout_add_seconds(3, self._confirm)
            return False
        # One additional fresh report bounds confirmation and avoids stale display.
        self.candidate = None
        self.last_reading = reading
        self.last_success = time.strftime('%H:%M:%S')
        self.item.set_label(f'Monster Pusat · {mouse_i18n.percent(reading.percent)}')
        connection = t('cable') if reading.wired else t('wireless')
        if reading.millivolts:
            connection += f' · {reading.millivolts} mV'
        self.connection.set_label(connection)
        self.updated.set_label(t('last_reading', time=self.last_success))
        self.indicator.set_label(f'{reading.percent}%{" ⚡" if reading.wired else ""}', '')
        self.indicator.set_icon_full(icon_path_for(reading.percent, reading.wired), connection)
        self.notify_low(reading)
        return False

    def notify_low(self, reading):
        if reading.wired or reading.percent >= LOW_BATTERY:
            self.last_notify = None
            return
        now = time.monotonic()
        if self.last_notify is not None and now - self.last_notify < 600:
            return
        notify = shutil.which('notify-send')
        if notify:
            try:
                subprocess.Popen([notify, '-u', 'critical', '-i', 'battery-low-symbolic',
                                  t('low_title'),
                                  t('low_body', percent=mouse_i18n.percent(reading.percent))],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.last_notify = now
            except OSError:
                logging.exception('Could not send the notification')

    def _confirm(self):
        self.confirm_source = None
        self.request_update()
        return False

    def tick(self):
        # Pick up a language chosen by command while the indicator is running.
        # The other labels are rewritten by the reading requested below.
        if mouse_i18n.refresh():
            self.refresh.set_label(t('refresh'))
            self.quit_item.set_label(t('quit'))
        self.request_update()
        return not self.closed

    def on_manual_refresh(self, _item):
        if self.confirm_source is not None:
            GLib.source_remove(self.confirm_source)
            self.confirm_source = None
        self.request_update()

    def on_quit(self, _item):
        self.closed = True
        for source in (self.confirm_source, self.periodic_source):
            if source is not None:
                GLib.source_remove(source)
        self.executor.shutdown(wait=False, cancel_futures=True)
        Gtk.main_quit()


def main():
    mouse_i18n.tolerate_limited_terminals()
    parser = argparse.ArgumentParser(description='Monster Pusat · Mouse Battery')
    mouse_i18n.add_arguments(parser)
    mouse_i18n.handle_arguments(parser, parser.parse_args())
    logging.basicConfig(level=logging.INFO)
    runtime = Path(os.environ.get('XDG_RUNTIME_DIR', Path.home() / '.cache' / 'mouse-battery'))
    runtime.mkdir(parents=True, exist_ok=True)
    with (runtime / 'mouse-battery.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            logging.info(t('already_running'))
            return
        MouseBatteryIndicator()
        Gtk.main()


if __name__ == '__main__':
    main()
