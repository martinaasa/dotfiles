"""Reconcile the workstation's GNOME window borders on dotfiles update."""
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.request

UUID = 'p7-borders@prasannavl.com'
SCHEMA = 'org.gnome.shell.extensions.p7-borders'
SHELL_SCHEMA = 'org.gnome.shell'
URL = f'https://extensions.gnome.org/download-extension/{UUID}.shell-extension.zip?version_tag=75727'
SHA256 = '2046fdf1c9b2cdad235b67a57dedb3c38f0fbe918ead7b37dd1c60efbc147504'
SUPPORTED = {'45', '46', '47', '48', '49', '50'}
SETTINGS = {
    'default-enabled': 'true',
    'default-width': '3',
    'default-active-color': "'#2b6cb0'",
    'default-inactive-color': "'#777777'",
}


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def install_extension():
    with tempfile.TemporaryDirectory(prefix='dotfiles-borders-') as directory:
        archive = Path(directory) / 'p7-borders.shell-extension.zip'
        with urllib.request.urlopen(URL, timeout=30) as response:
            data = response.read(2 * 1024 * 1024 + 1)
        if hashlib.sha256(data).hexdigest() != SHA256:
            raise RuntimeError('P7 Borders download does not match the pinned checksum')
        archive.write_bytes(data)
        run('gnome-extensions', 'install', str(archive))


def reconcile():
    try:
        version = run('gnome-shell', '--version')
    except FileNotFoundError:
        print('P7 Borders: GNOME Shell is not installed; skipping.')
        return
    match = re.search(r'GNOME Shell (\d+)', version)
    if not match or match[1] not in SUPPORTED:
        print(f'P7 Borders: unsupported GNOME version ({version}); skipping.')
        return
    bus = Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')) / 'bus'
    if not os.environ.get('DBUS_SESSION_BUS_ADDRESS') and bus.is_socket():
        os.environ['DBUS_SESSION_BUS_ADDRESS'] = f'unix:path={bus}'
    if not os.environ.get('DBUS_SESSION_BUS_ADDRESS'):
        print('P7 Borders: no user D-Bus session; run dotfiles update from GNOME.')
        return
    os.environ['GSETTINGS_BACKEND'] = 'dconf'
    target = Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share')) / 'gnome-shell/extensions' / UUID
    shell = ('gsettings',)
    if not target.exists():
        install_extension()
        print('P7 Borders installed. Sign out and back in if borders do not appear.')
    metadata = json.loads((target / 'metadata.json').read_text())
    if metadata.get('uuid') != UUID or match[1] not in metadata.get('shell-version', []):
        raise RuntimeError('Installed P7 Borders is incompatible with this GNOME version')
    schemas = target / 'schemas'
    if not (schemas / 'gschemas.compiled').is_file():
        run('glib-compile-schemas', '--strict', str(schemas))
    # gsettings expects the schema after the get/set subcommand.
    def setting(key, value, schema=SCHEMA, directory=schemas):
        prefix = shell + ('--schemadir', str(directory)) if directory else shell
        command = (*prefix, 'get', schema, key)
        if run(*command) != value:
            run(*prefix, 'set', schema, key, value)
            if run(*command) != value:
                raise RuntimeError(f'Could not verify {key}')
    for key, value in SETTINGS.items():
        setting(key, value)
    for key, enable in [('disabled-extensions', False), ('enabled-extensions', True)]:
        raw = run(*shell, 'get', SHELL_SCHEMA, key)
        items = ast.literal_eval(raw.removeprefix('@as '))
        if (UUID in items) != enable:
            if enable:
                items.append(UUID)
            else:
                items.remove(UUID)
            setting(key, repr(items) if items else '@as []', SHELL_SCHEMA, None)
    if run(*shell, 'get', SHELL_SCHEMA, 'disable-user-extensions') == 'true':
        print('P7 Borders configured; GNOME has globally disabled user extensions.')
    else:
        print('P7 Borders configured (3 px, blue/gray).')


if __name__ == '__main__':
    reconcile()
