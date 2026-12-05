"""Refresh the local Codex app-server from an updated CLI on Ubuntu."""

import base64
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pty
import re
import select
import signal
import socket
import struct
import subprocess
import sys
import time


DAEMON = ('app-server', 'daemon')
MINIMUM_DRAIN_VERSION = (0, 158, 0)
INSTALL_PROMPT = b'Copy this package? [y/N]:'
STOPPED_INSTALL = re.compile(
    rb'Replace installed daemon version [^\r\n]+\r?\n'
    rb'The daemon package will be installed in [^\r\n]+\r?\n'
    rb'The selected package will be pinned\. Run `codex app-server daemon update` '
    rb'to return to production updates\.\r?\nCopy this package\? \[y/N\]:\s*$'
)


class Deferred(Exception):
    """Maintenance can be retried without failing the system upgrade."""


class RpcError(Exception):
    def __init__(self, method, error):
        self.code = error['code']
        self.message = error['message']
        super().__init__(f'{method}: {self.message}')


class AppServer:
    """The local Codex control socket speaks JSON-RPC over WebSocket."""

    def __init__(self, connection, reader):
        self.connection = connection
        self.reader = reader
        self.request_id = 0
        self.deadline = time.monotonic() + 15
        key = base64.b64encode(os.urandom(16))
        accept = base64.b64encode(hashlib.sha1(key + b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest())
        self.connection.sendall(
            b'GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
            b'Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: ' + key + b'\r\n\r\n'
        )
        response = self.reader.readline(4096).split()
        if response[:2] != [b'HTTP/1.1', b'101']:
            raise ValueError('Codex refused the WebSocket handshake')
        accepted = False
        for _ in range(32):
            name, _, value = self.reader.readline(4096).partition(b':')
            if name.lower() == b'sec-websocket-accept' and value.strip() == accept:
                accepted = True
            if name == b'\r\n':
                if accepted:
                    break
                raise ValueError('unverified WebSocket handshake')
        else:
            raise ValueError('invalid WebSocket headers')

    def send_frame(self, opcode, data):
        mask = os.urandom(4)
        size = len(data)
        length = bytes([0x80 | size]) if size < 126 else b'\xfe' + struct.pack('!H', size)
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(data))
        self.connection.sendall(bytes([0x80 | opcode]) + length + mask + masked)

    def send(self, message):
        self.send_frame(1, json.dumps(message).encode())

    def read_exact(self, size):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('checking app-server activity timed out')
        self.connection.settimeout(remaining)
        data = self.reader.read(size)
        if len(data) != size:
            raise ValueError('incomplete WebSocket frame')
        return data

    def request(self, method, params):
        self.request_id += 1
        self.send({'id': self.request_id, 'method': method, 'params': params})
        while True:
            opcode, size = self.read_exact(2)
            if opcode not in (0x81, 0x89, 0x8a) or size & 0x80:
                raise ValueError('unexpected WebSocket frame')
            if size >= 126:
                format_string = '!H' if size == 126 else '!Q'
                size, = struct.unpack(format_string, self.read_exact(struct.calcsize(format_string)))
            if size > 1_000_000:
                raise ValueError('app-server reply is too large')
            data = self.read_exact(size)
            if opcode == 0x89:
                self.send_frame(10, data)
            if opcode != 0x81:
                continue
            message = json.loads(data)
            if not isinstance(message, dict):
                raise ValueError('invalid JSON-RPC response')
            if message.get('id') == self.request_id and 'method' not in message:
                if 'error' in message:
                    raise RpcError(method, message['error'])
                return message['result']


def version(text):
    if not re.fullmatch(r'\d+\.\d+\.\d+', text):
        raise Deferred(f'cannot compare Codex version {text!r}')
    return tuple(map(int, text.split('.')))


def app_server_version(user_agent):
    # The originator can contain spaces, as in "Codex Desktop/0.174.0 ...".
    if isinstance(user_agent, str):
        fields = user_agent.partition('/')[2].split(maxsplit=1)
        if fields:
            return fields[0]
    raise Deferred('the app-server did not report a version')


def loaded_threads(server):
    result = server.request('thread/loaded/list', {})
    # With no page size, Codex returns all loaded threads in one reply.
    if result['nextCursor'] is not None or not isinstance(result['data'], list):
        raise ValueError('could not enumerate all loaded Codex threads')
    return set(result['data'])


def require_idle(server):
    threads = loaded_threads(server)
    for thread_id in threads:
        params = {'threadId': thread_id}
        thread = server.request('thread/read', params)['thread']
        if thread['status']['type'] != 'idle':
            raise Deferred('a Codex thread is active or its status is unknown')
        for method in ('thread/backgroundTerminals/list', 'thread/queue/list'):
            if method == 'thread/queue/list' and thread.get('ephemeral'):
                continue  # Codex does not accept queued submissions on ephemeral threads.
            try:
                result = server.request(method, {**params, 'limit': 1})
            except RpcError as error:
                if method == 'thread/queue/list' and (
                    error.code == -32601 or error.message == 'user message queue is unavailable'
                ):
                    continue
                raise
            if result['data'] != [] or result['nextCursor'] is not None:
                raise Deferred('Codex has queued work or a background terminal')
    if threads != loaded_threads(server):
        raise Deferred('the loaded threads changed during the activity check')


def drain(path, expected_version, pending):
    """Return whether a server stopped or a previous stop needs to be recovered."""
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(3)
        try:
            connection.connect(str(path))
        except OSError as error:
            if error.errno in (errno.ENOENT, errno.ECONNREFUSED):
                return pending.exists()
            raise

        pid, uid, _ = struct.unpack('3i', connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != os.geteuid() or pid <= 1:
            raise Deferred('the control socket belongs to another user or process namespace')
        if not hasattr(os, 'pidfd_open') or not hasattr(signal, 'pidfd_send_signal'):
            raise Deferred('safe restart requires Linux pidfds and Python 3.9 or later')
        pidfd = os.pidfd_open(pid)
        try:
            with connection.makefile('rb') as reader:
                server = AppServer(connection, reader)
                response = server.request('initialize', {
                    # The daemon probe name leaves the server's client identity alone.
                    'clientInfo': {'name': 'codex_app_server_daemon', 'version': expected_version},
                    'capabilities': {'experimentalApi': True},
                })
                server.send({'method': 'initialized'})
                current = app_server_version(response.get('userAgent'))
                current_version = version(current)
                if current_version >= version(expected_version):
                    pending.unlink(missing_ok=True)
                    print(f'Codex app-server {current} is already current.')
                    return False
                if current_version < MINIMUM_DRAIN_VERSION:
                    raise Deferred(f'graceful draining is unverified for app-server {current}')
                process = Path(f'/proc/{pid}')
                arguments = (process / 'cmdline').read_bytes().split(b'\0')
                signals = dict(line.split(':', 1) for line in (process / 'status').read_text().splitlines())
                hangup_caught = int(signals['SigCgt'], 16) & (1 << (signal.SIGHUP - 1))
                if b'app-server' not in arguments or not hangup_caught:
                    raise Deferred('the socket peer does not have the Codex app-server drain handler')
                require_idle(server)
                pending.touch(mode=0o600)
                # Codex rejects new turns on SIGHUP and drains admitted work without forcing exit.
                signal.pidfd_send_signal(pidfd, signal.SIGHUP)
            if not select.select([pidfd], [], [], 60)[0]:
                raise Deferred('the app-server is still draining, retry to finish the update')
            return True
        finally:
            os.close(pidfd)


def install_while_stopped(cli):
    """Confirm Codex's own install prompt only when it reports no restart."""
    # --yes could replace a new daemon started by the desktop client during the update.
    master, slave = pty.openpty()
    with os.fdopen(master, 'rb', buffering=0) as terminal, os.fdopen(slave, 'rb', buffering=0) as tty:
        process = subprocess.Popen([cli, *DAEMON, 'update', '--from-cli'], stdin=tty, stdout=tty, stderr=tty)
        try:
            tty.close()
            output = b''
            deadline = time.monotonic() + 120
            confirmed = False
            while time.monotonic() < deadline and select.select(
                [master], [], [], max(0, deadline - time.monotonic())
            )[0]:
                try:
                    chunk = terminal.read(4096)
                except OSError as error:
                    if error.errno != errno.EIO:  # Linux PTY EOF after the child exits.
                        raise
                    break
                if not chunk:
                    break
                output += chunk
                if INSTALL_PROMPT in output and not confirmed:
                    if b'The running daemon will restart;' in output:
                        os.write(master, b'n\n')
                        process.wait(timeout=10)
                        raise Deferred('another Codex app-server started during maintenance')
                    if not STOPPED_INSTALL.search(output):
                        raise RuntimeError('unrecognized Codex daemon confirmation')
                    os.write(master, b'y\n')
                    confirmed = True
            else:
                raise RuntimeError('Codex daemon package installation timed out')
            if process.wait(timeout=10) != 0 or not confirmed:
                raise RuntimeError(f'Codex daemon package installation failed:\n{output.decode(errors="replace").strip()}')
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def update(cli, expected_version, codex_home):
    state = codex_home / 'app-server-daemon'
    state.mkdir(mode=0o700, exist_ok=True)
    pending = state / 'dotfiles-update-pending'
    control = codex_home / 'app-server-control/app-server-control.sock'
    with (state / 'dotfiles-update.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise Deferred('another dotfiles Codex update is in progress') from error
        help_result = subprocess.run([cli, *DAEMON, 'update', '--help'], capture_output=True, timeout=10)
        if help_result.returncode or b'--from-cli' not in help_result.stdout:
            raise Deferred('this CLI does not support installing a daemon package from the CLI')
        settings_path = state / 'settings.json'
        overrides = []
        if settings_path.is_file():
            settings = json.loads(settings_path.read_text())
            for name, enabled in settings.get('featureOverrides', {}).items():
                overrides.extend(('--enable' if enabled else '--disable', name))
        try:
            if not drain(control, expected_version, pending):
                return
        except (OSError, RpcError, ValueError, KeyError, TypeError) as error:
            raise Deferred(f'could not verify or drain the local app-server ({error})') from error
        install_while_stopped(cli)
        # The local SSH control socket works independently of the Remote Control relay.
        started = subprocess.check_output([cli, *overrides, *DAEMON, 'start'], text=True, timeout=60)
        running = json.loads(started)['appServerVersion']
        if version(running) < version(expected_version):
            raise RuntimeError(f'app-server is still on {running}, expected {expected_version}')
        pending.unlink()
        print(f'Codex app-server {running} is ready.')


if __name__ == '__main__':
    executable, cli_version, directory = sys.argv[1:]
    try:
        name, _, expected = cli_version.partition(' ')
        if name != 'codex-cli':
            raise Deferred(f'unrecognized CLI version {cli_version!r}')
        version(expected)
        update(executable, expected, Path(directory))
    except Deferred as error:
        print(f'Codex app-server update deferred: {error}.')
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError) as error:
        sys.exit(f'Codex app-server update failed: {error}')
