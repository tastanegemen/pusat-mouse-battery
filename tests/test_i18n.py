import contextlib
import io
import os
from pathlib import Path
import string
import tempfile
import unittest
from unittest.mock import patch

import mouse_battery as core
import mouse_i18n as i18n


def fields(text):
    return sorted(name for _, name, _, _ in string.Formatter().parse(text) if name)


class LanguageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Path(temp.name)
        for patcher in (patch.object(i18n, '_current', None),
                        patch.dict(os.environ, {'XDG_CONFIG_HOME': temp.name})):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.locale(LANG='de_DE.UTF-8')

    def locale(self, **values):
        for name in ('LANGUAGE', 'LC_ALL', 'LC_MESSAGES', 'LANG'):
            os.environ.pop(name, None)
        os.environ.update(values)

    def run_cli(self, *args):
        out = io.StringIO()
        with patch('sys.argv', ['mouse_battery.py', *args]), \
             patch.object(core, 'battery_hidraw', return_value=None), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = core.main()
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue()

    def test_twenty_complete_translations(self):
        self.assertEqual(len(i18n.LANGUAGES), 20)
        self.assertEqual({p.stem for p in i18n.LOCALE_DIR.glob('*.json')}, set(i18n.LANGUAGES))
        english = i18n.messages('en')
        for code in i18n.LANGUAGES:
            translated = i18n.messages(code)
            self.assertEqual(set(translated), set(english), code)
            for key, text in translated.items():
                with self.subTest(code=code, key=key):
                    self.assertTrue(text.strip())
                    self.assertEqual(fields(text), fields(english[key]))

    def test_system_language(self):
        for env, expected in (
                ({'LANG': 'es_ES.UTF-8'}, 'es'),
                ({'LANG': 'pt_BR.UTF-8'}, 'pt'),
                ({'LANG': 'es_ES.UTF-8', 'LC_MESSAGES': 'fr_FR.UTF-8'}, 'fr'),
                ({'LANG': 'es_ES.UTF-8', 'LC_ALL': 'ja_JP.UTF-8'}, 'ja'),
                ({'LANG': 'ca_ES.UTF-8', 'LANGUAGE': 'ca:es:en'}, 'es'),
                ({'LANG': 'C.UTF-8', 'LANGUAGE': 'es'}, 'en'),
                ({'LANG': 'sw_KE.UTF-8'}, 'en'),
                ({}, 'en')):
            with self.subTest(env=env):
                self.locale(**env)
                self.assertEqual(i18n.system_language(), expected)

    def test_command_choice_is_remembered_until_auto(self):
        self.assertIn('USB-Empfänger nicht gefunden', self.run_cli()[1])
        self.assertIn('Idioma: Español', self.run_cli('--lang', 'es-MX')[1])
        i18n._current = None  # a later start
        self.assertIn('No se encontró el receptor USB', self.run_cli()[1])
        self.assertIn('Sprache: Deutsch (auto)', self.run_cli('--lang', 'auto')[1])
        i18n._current = None
        self.assertIn('USB-Empfänger nicht gefunden', self.run_cli()[1])

    def test_unknown_language_is_rejected_and_not_saved(self):
        self.assertEqual(self.run_cli('--lang', 'xx')[0], 2)
        self.assertFalse(i18n.config_path().exists())

    def test_damaged_choice_falls_back_to_system(self):
        i18n.config_path().parent.mkdir()
        for content in (b'../../etc', b'\xff\xfe', b''):
            i18n.config_path().write_bytes(content)
            i18n.refresh()
            self.assertEqual(i18n.t('quit'), 'Beenden')

    def test_list_and_help(self):
        code, out = self.run_cli('--list-langs')
        self.assertEqual((code, len(out.splitlines())), (0, 20))
        self.assertIn('* de Deutsch', out)
        for language in i18n.LANGUAGES:
            i18n.save_language(language)
            self.assertEqual(self.run_cli('--help')[0], 0, language)


if __name__ == '__main__':
    unittest.main()
