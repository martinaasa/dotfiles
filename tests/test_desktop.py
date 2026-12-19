import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('desktop_settings', ROOT / 'lib/desktop_settings.py')
desktop = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(desktop)


class DesktopTests(unittest.TestCase):
    def test_fresh_install_and_repeat_preserves_other_extensions(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'gnome-shell/extensions' / desktop.UUID
            settings = {('org.gnome.shell', 'enabled-extensions'): "['other@example']",
                        ('org.gnome.shell', 'disabled-extensions'): "['another@example', '" + desktop.UUID + "']",
                        ('org.gnome.shell', 'disable-user-extensions'): 'false'}
            changes = []

            def install():
                (target / 'schemas').mkdir(parents=True)
                (target / 'metadata.json').write_text(json.dumps({'uuid': desktop.UUID, 'shell-version': ['50']}))
                changes.append('install')

            def run(*args):
                if args[0] == 'gnome-shell':
                    return 'GNOME Shell 50.1'
                if args[0] == 'glib-compile-schemas':
                    (target / 'schemas/gschemas.compiled').touch()
                    changes.append('compile')
                    return ''
                self.assertEqual(args[0], 'gsettings')
                verb, schema, key, *value = args[3:] if args[1] == '--schemadir' else args[1:]
                if verb == 'get':
                    return settings.get((schema, key), 'unset')
                self.assertEqual(verb, 'set')
                settings[schema, key] = value[0]
                changes.append(key)
                return ''

            with patch.dict(os.environ, {'XDG_DATA_HOME': folder, 'DBUS_SESSION_BUS_ADDRESS': 'test'}), \
                    patch.object(desktop, 'run', side_effect=run), patch.object(desktop, 'install_extension', side_effect=install):
                desktop.reconcile()
                self.assertEqual(settings[desktop.SHELL_SCHEMA, 'enabled-extensions'], repr(['other@example', desktop.UUID]))
                self.assertEqual(settings[desktop.SHELL_SCHEMA, 'disabled-extensions'], "['another@example']")
                for key, value in desktop.SETTINGS.items():
                    self.assertEqual(settings[desktop.SCHEMA, key], value)
                self.assertIn('install', changes)
                changes.clear()
                desktop.reconcile()
                self.assertEqual(changes, [])

    def test_unsupported_gnome_skips_installation(self):
        with patch.object(desktop, 'run', return_value='GNOME Shell 51.0') as run, \
                patch.object(desktop, 'install_extension') as install:
            desktop.reconcile()
            run.assert_called_once_with('gnome-shell', '--version')
            install.assert_not_called()
