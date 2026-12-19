"""Manage Ubuntu locale settings for the selected dotfiles package profile."""

import fnmatch
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys


LANG = 'en_GB.UTF-8'
REGION = 'sv_SE.UTF-8'
ZONE = 'Europe/Stockholm'
LOCALE = {
    'LANG': LANG, 'LANGUAGE': 'en_GB:en', 'LC_MESSAGES': LANG, 'LC_ALL': None,
    **{'LC_' + key: REGION for key in (
        'CTYPE', 'NUMERIC', 'TIME', 'COLLATE', 'MONETARY', 'PAPER', 'NAME',
        'ADDRESS', 'TELEPHONE', 'MEASUREMENT', 'IDENTIFICATION')},
}
# GVariant literals work in both gsettings and GLib schema overrides.
DESKTOP = {
    'org.gnome.system.locale': ('region', repr(REGION)),
    'org.gnome.desktop.interface': ('clock-format', "'24h'"),
    'org.gnome.desktop.calendar': ('week-start-day', "'monday'"),
    'org.gnome.desktop.datetime': ('automatic-timezone', 'false'),
}
SCHEMAS = Path('/usr/share/glib-2.0/schemas')
OVERRIDE = SCHEMAS / '99_dotfiles-locale.gschema.override'
ETC = Path('/etc')


def read(path):
    try:
        return path.read_text()
    except FileNotFoundError:
        return ''


def assignments(path):
    values = {}
    for line in read(path).splitlines():
        match = re.fullmatch(r'\s*(\w+)\s*=\s*(.*)', line)
        if match:
            words = shlex.split(match[2], comments=True)
            values[match[1]] = ' '.join(words)
    return values


def run(*args, env=None, content=None):
    result = subprocess.run(args, text=True, input=content, capture_output=content is None,
                            env=dict(os.environ, LC_ALL='C', LANGUAGE='C', **(env or {})))
    if result.returncode:
        raise RuntimeError(f'{shlex.join(args)}: {(result.stderr or "failed").strip()}')
    return (result.stdout or '').strip()


def normalized(value):
    return value.lower().replace('utf-8', 'utf8')


class Settings:
    def __init__(self, apply=False):
        self.apply = apply
        self.changes = 0
        self.errors = 0

    def change(self, description):
        print(f'  {description}', flush=True)
        self.changes += 1
        return self.apply

    def unavailable(self, message):
        print(f'  Cannot verify or apply {message}', file=sys.stderr)
        self.errors += 1

    def packages(self, workstation):
        required = ['locales', 'tzdata']
        if workstation:
            required += ['accountsservice', 'language-pack-gnome-en', 'libglib2.0-bin',
                         'gsettings-desktop-schemas', 'dconf-gsettings-backend']
        installed = run('dpkg-query', '-W', '-f=${db:Status-Status} ${Package}\\n').splitlines()
        missing = [name for name in required if 'installed ' + name not in installed]
        if missing and self.change('Install ' + ' '.join(missing)):
            subprocess.run(['sudo', 'apt-get', 'install', '--no-install-recommends',
                            '--no-remove', '-y', *missing], check=True)

    def system_locale(self):
        generated = {normalized(name) for name in run('locale', '-a').splitlines()}
        missing = [name for name in (LANG, REGION) if normalized(name) not in generated]
        if missing and self.change('Generate ' + ' '.join(missing)):
            subprocess.run(['sudo', 'locale-gen', *missing], check=True)

        current = assignments(ETC / 'locale.conf')
        updates = []
        for key, value in LOCALE.items():
            if current.get(key) != value:
                self.change(f'locale.conf {key}: {current.get(key)!r} -> {value or "unset"}')
                updates.append(key if value is None else f'{key}={value}')
        if updates and self.apply:
            run('sudo', 'update-locale', *updates)

    def time(self):
        state = dict(line.split('=', 1) for line in run(
            'timedatectl', 'show', '-p', 'Timezone', '-p', 'NTP', '-p', 'CanNTP').splitlines())
        if not state.get('Timezone'):
            self.unavailable('time zone')
        elif state['Timezone'] != ZONE and self.change(f"Time zone: {state['Timezone']} -> {ZONE}"):
            run('sudo', 'timedatectl', 'set-timezone', ZONE)
        if state.get('NTP') == 'no' and state.get('CanNTP') == 'yes':
            if self.change('Enable NTP with the existing service'):
                run('sudo', 'timedatectl', 'set-ntp', 'true')
        elif state.get('NTP') != 'yes':
            self.unavailable('NTP (no available time synchronisation service)')

    def defaults(self):
        content = ''.join(f'[{schema}]\n{key}={value}\n' for schema, (key, value) in DESKTOP.items())
        if read(OVERRIDE) != content:
            if self.change(f'Install {OVERRIDE} and compile GNOME defaults\n{content.rstrip()}'):
                run('sudo', 'install', '-m', '0644', '/dev/stdin', str(OVERRIDE), content=content)
                run('sudo', 'glib-compile-schemas', str(SCHEMAS))
            return
        # A previous compile may have failed, or a later override may take precedence.
        for schema, (key, value) in DESKTOP.items():
            current = run('gsettings', 'get', schema, key, env={'GSETTINGS_BACKEND': 'memory'})
            if current != value:
                if self.change(f'Recompile GNOME defaults ({key}: {current} -> {value})'):
                    run('sudo', 'glib-compile-schemas', str(SCHEMAS))
                break

    def account(self):
        bus = ('busctl', '--system', '--allow-interactive-authorization=no')
        service = 'org.freedesktop.Accounts'
        path = shlex.split(run(*bus, 'call', service, '/org/freedesktop/Accounts',
                               service, 'FindUserById', 'x', str(os.getuid())))[1]
        user = (service, path, service + '.User')
        for prop, value in [('Language', LANG), ('FormatsLocale', REGION)]:
            try:
                current = shlex.split(run(*bus, 'get-property', *user, prop))[1]
                # Ubuntu can return a language code without the encoding.
                if normalized(current) not in (normalized(value), normalized(value.split('.')[0])):
                    if self.change(f'AccountsService {prop}: {current!r} -> {value}'):
                        run(*bus, 'call', *user, 'Set' + prop, 's', value)
            except (OSError, RuntimeError) as error:
                self.unavailable(f'AccountsService {prop}: {error}')

    def desktop(self):
        address = os.environ.get('DBUS_SESSION_BUS_ADDRESS')
        socket = Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')) / 'bus'
        if not address and socket.is_socket():
            address = f'unix:path={socket}'
        if not address:
            keys = ', '.join(f'{key}={value}' for key, value in DESKTOP.values())
            self.unavailable(f'GNOME user settings (no user D-Bus session, retry from GNOME): {keys}')
            return
        env = {'DBUS_SESSION_BUS_ADDRESS': address, 'GSETTINGS_BACKEND': 'dconf'}
        run('busctl', '--user', '--no-pager', 'list', env=env)
        for schema, (key, value) in DESKTOP.items():
            try:
                current = run('gsettings', 'get', schema, key, env=env)
                if current != value:
                    if run('gsettings', 'writable', schema, key, env=env) != 'true':
                        self.unavailable(f'{schema} {key} locked at {current}, expected {value}')
                    elif self.change(f'GNOME user {key}: {current} -> {value}'):
                        run('gsettings', 'set', schema, key, value, env=env)
            except (OSError, RuntimeError) as error:
                self.unavailable(f'{schema} {key}: {error}')

    def check(self, profile):
        workstation = profile == 'workstation'
        self.packages(workstation)
        checks = [self.system_locale, self.time]
        if workstation:
            checks.extend([self.defaults, self.account, self.desktop])
        for check in checks:
            try:
                check()
            except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
                self.unavailable(f'{check.__name__}: {error}')
        if not self.apply and not self.changes and not self.errors:
            print('Persisted settings match.')


def session_report(profile):
    ssh = os.environ.get('SSH_CONNECTION') or os.environ.get('SSH_CLIENT')
    missing = []
    for key, value in LOCALE.items():
        current = os.environ.get(key)
        if current is None and value is not None:
            missing.append(key)
        elif current != value:
            print(f'Inherited session only: {key}={current!r} (expected {value!r})')
    if missing:
        print('Inherited session only: unset ' + ', '.join(missing))
    if ssh:
        print('SSH session: forwarded locale variables may override login defaults.')
    if profile == 'server':
        folder = ETC / 'ssh'
        for path in [folder / 'sshd_config', *sorted(folder.glob('sshd_config.d/*.conf'))]:
            try:
                for line in read(path).splitlines():
                    fields = line.partition('#')[0].replace('=', ' ').split()
                    if fields and fields[0].lower() == 'acceptenv':
                        patterns = [p for p in fields[1:] if any(fnmatch.fnmatchcase(k, p) for k in LOCALE)]
                        if patterns:
                            print(f'Possible SSH locale forwarding: {path} AcceptEnv {" ".join(patterns)}')
            except OSError as error:
                print(f'Cannot inspect SSH forwarding: {error}', file=sys.stderr)


def main(profile, action, option=None):
    release = assignments(ETC / 'os-release')
    if release.get('ID') != 'ubuntu' or release.get('VERSION_ID') != '26.04':
        print('Locale management requires Ubuntu 26.04 LTS.', file=sys.stderr)
        return 2
    apply = action == 'apply' and option is None
    if apply and os.getuid() == 0:
        print('Run as your normal login user, without sudo.', file=sys.stderr)
        return 2
    print(f'Package profile: {profile} ({option or action})')
    settings = Settings(apply)
    settings.check(profile)
    failed = bool(settings.errors)
    if apply:
        print('Verifying persisted settings...')
        verified = Settings()
        verified.check(profile)
        if settings.changes:
            print('Sign in again to inherit the new defaults.')
        failed = failed or bool(verified.changes or verified.errors)
    session_report(profile)
    return int(failed)


if __name__ == '__main__':
    try:
        sys.exit(main(*sys.argv[1:]))
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f'Locale: {error}')
