#!/usr/bin/python3
"""Interface language: saved choice first, then the system locale, then English."""
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import sys

LANGUAGES = {
    'en': 'English', 'zh': '简体中文', 'hi': 'हिन्दी', 'es': 'Español',
    'ar': 'العربية', 'fr': 'Français', 'bn': 'বাংলা', 'pt': 'Português',
    'ru': 'Русский', 'ur': 'اردو', 'id': 'Bahasa Indonesia', 'de': 'Deutsch',
    'ja': '日本語', 'tr': 'Türkçe', 'ko': '한국어', 'vi': 'Tiếng Việt',
    'it': 'Italiano', 'fa': 'فارسی', 'pl': 'Polski', 'nl': 'Nederlands',
}
AUTO = 'auto'
DEFAULT = 'en'
LOCALE_DIR = Path(__file__).resolve().parent / 'locales'
_current = None


def normalize(value):
    """Reduce a locale name such as pt_BR.UTF-8 or zh-CN to its language code."""
    return re.split(r'[_.@-]', value.strip().lower(), maxsplit=1)[0]


def system_language():
    """Follow gettext's variable precedence; unsupported locales use English."""
    env = os.environ
    locale = env.get('LC_ALL') or env.get('LC_MESSAGES') or env.get('LANG') or 'C'
    if normalize(locale) in ('c', 'posix'):
        return DEFAULT
    for candidate in env.get('LANGUAGE', '').split(':') + [locale]:
        if normalize(candidate) in LANGUAGES:
            return normalize(candidate)
    return DEFAULT


def config_path():
    base = os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config'
    return Path(base) / 'mouse-battery' / 'language'


def saved_language():
    try:
        code = config_path().read_text(encoding='utf-8').strip()
    except (OSError, ValueError):
        return None
    return code if code in LANGUAGES else None


def refresh():
    """Load the active language; return whether it changed."""
    global _current
    previous, _current = _current, saved_language() or system_language()
    return _current != previous


def save_language(code):
    """Remember a language for every later start; AUTO removes the choice."""
    path = config_path()
    if code == AUTO:
        path.unlink(missing_ok=True)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code + '\n', encoding='utf-8')
    refresh()


@lru_cache(maxsize=None)
def messages(code):
    return json.loads((LOCALE_DIR / f'{code}.json').read_text(encoding='utf-8'))


def t(key, **values):
    if _current is None:
        refresh()
    return messages(_current)[key].format(**values)


def percent(value):
    return t('percent', n=value)


def add_arguments(parser):
    parser.add_argument('--lang', type=normalize, choices=[AUTO, *LANGUAGES],
                        metavar='CODE', help=t('help_lang'))
    parser.add_argument('--list-langs', action='store_true', help=t('help_list'))


def handle_arguments(parser, args):
    """Apply the language options shared by the reader and the indicator."""
    if args.lang:
        try:
            save_language(args.lang)
        except OSError as exc:
            parser.error(str(exc))
        suffix = f' ({AUTO})' if args.lang == AUTO else ''
        print(t('language_set', name=LANGUAGES[_current]) + suffix, flush=True)
    if args.list_langs:
        if _current is None:
            refresh()
        for code, name in LANGUAGES.items():
            print('*' if code == _current else ' ', code, name)
        parser.exit()


def tolerate_limited_terminals():
    """Print '?' instead of failing where the terminal is not UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='replace')


if __name__ == '__main__':  # used by install.sh: mouse_i18n.py MESSAGE_KEY
    tolerate_limited_terminals()
    print(t(sys.argv[1]))
