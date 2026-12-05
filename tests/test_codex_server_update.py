import base64
import hashlib
import json
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from lib import codex_server_update as updater


def page(*items, cursor=None):
    return {'data': list(items), 'nextCursor': cursor}


class ServerUpdateTests(unittest.TestCase):
    def test_reads_version_from_desktop_originator_with_spaces(self):
        for originator in ('codex_app_server_daemon', 'Codex Desktop'):
            with self.subTest(originator=originator):
                agent = f'{originator}/0.158.0 (Linux 6.8.0; x86_64) xterm (Codex Desktop; 26.1205.1)'
                self.assertEqual(updater.app_server_version(agent), '0.158.0')

    def test_defers_when_the_server_does_not_report_a_version(self):
        for agent in (None, '', 'Codex Desktop', 'Codex Desktop/   '):
            with self.subTest(agent=agent), self.assertRaisesRegex(updater.Deferred, 'did not report a version'):
                updater.app_server_version(agent)

    def test_idle_audit_checks_work_and_fails_closed(self):
        idle = {'thread': {'status': {'type': 'idle'}}}
        active = {'thread': {'status': {'type': 'active', 'activeFlags': ['waitingOnApproval']}}}
        for responses in (
            [page('one'), active],
            [page('one'), idle, page('terminal')],
            [page('one'), idle, page(), page('queued message')],
            [page('one'), idle, page(), page(), page('two')],
        ):
            with self.subTest(responses=responses):
                server = Mock()
                server.request.side_effect = responses
                with self.assertRaises(updater.Deferred):
                    updater.require_idle(server)
        server = Mock()
        server.request.side_effect = [page('one'), idle, page(), page(), page('one')]
        updater.require_idle(server)
        self.assertEqual(server.request.call_count, 5)

    def test_handles_old_servers_without_a_queue_and_rejects_other_rpc_errors(self):
        for code, allowed in ((-32601, True), (-32603, False)):
            server = Mock()
            server.request.side_effect = [
                page('one'), {'thread': {'status': {'type': 'idle'}}}, page(),
                updater.RpcError('thread/queue/list', {'code': code, 'message': 'method failed'}), page('one'),
            ]
            if allowed:
                updater.require_idle(server)
            else:
                with self.assertRaises(updater.RpcError):
                    updater.require_idle(server)

    def test_idle_ephemeral_threads_have_no_queue(self):
        server = Mock()
        idle = {'thread': {'ephemeral': True, 'status': {'type': 'idle'}}}
        server.request.side_effect = [page('one'), idle, page(), page('one')]
        updater.require_idle(server)
        self.assertNotIn('thread/queue/list', [call.args[0] for call in server.request.call_args_list])

    def test_websocket_rpc_uses_masked_requests_and_reads_the_matching_reply(self):
        client, peer = socket.socketpair()
        self.addCleanup(client.close)
        self.addCleanup(peer.close)
        client.settimeout(3)
        peer.settimeout(3)
        received = []

        def fake_server():
            with peer.makefile('rb') as reader:
                headers = reader.readline()  # GET
                while not headers.endswith(b'\r\n\r\n'):
                    headers += reader.readline()
                key = next(line.split(b': ', 1)[1] for line in headers.splitlines()
                           if line.startswith(b'Sec-WebSocket-Key:'))
                accept = base64.b64encode(hashlib.sha1(key + b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest())
                peer.sendall(b'HTTP/1.1 101 Switching Protocols\r\nSec-WebSocket-Accept: ' + accept + b'\r\n\r\n')
                opcode, size = reader.read(2)
                mask = reader.read(4)
                wire = reader.read(size & 0x7f)
                received.append((opcode, size & 0x80, json.loads(bytes(byte ^ mask[index % 4]
                                                                      for index, byte in enumerate(wire)))))
                notice = json.dumps({'method': 'unrelated'}).encode()
                result = json.dumps({'id': 1, 'result': {'info': 'x' * 160}}).encode()
                peer.sendall(bytes([0x81, len(notice)]) + notice + b'\x81\x7e' + struct.pack('!H', len(result)) + result)

        thread = threading.Thread(target=fake_server, daemon=True)
        thread.start()
        with client.makefile('rb') as reader:
            server = updater.AppServer(client, reader)
            self.assertEqual(server.request('thread/loaded/list', {}), {'info': 'x' * 160})
        thread.join(timeout=3)
        self.assertEqual(received, [(0x81, 0x80, {'id': 1, 'method': 'thread/loaded/list', 'params': {}})])

    def test_package_confirmation_declines_restarting_a_new_daemon(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            cli = base / 'codex'
            response = base / 'response'
            for restarting in (False, True):
                dialogue = (
                    'Replace installed daemon version unknown with CLI version 0.174.0 from /tmp/source.\n'
                    'The daemon package will be installed in /tmp/dedicated.\n'
                    'The selected package will be pinned. Run `codex app-server daemon update` to return to production updates.\n'
                )
                if restarting:
                    dialogue += 'The running daemon will restart; active or queued work may be interrupted.\n'
                dialogue += 'Copy this package? [y/N]:'
                cli.write_text(f'#!{sys.executable}\n'
                               'from pathlib import Path\n'
                               f'print({dialogue!r}, flush=True)\n'
                               f'Path({str(response)!r}).write_text(input())\n')
                cli.chmod(0o700)
                if restarting:
                    with self.assertRaises(updater.Deferred):
                        updater.install_while_stopped(cli)
                else:
                    updater.install_while_stopped(cli)
                self.assertEqual(response.read_text(), 'n' if restarting else 'y')

    def test_pending_server_update_recovers_and_keeps_settings(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            state = directory / 'app-server-daemon'
            state.mkdir()
            pending = state / 'dotfiles-update-pending'
            pending.touch()
            (state / 'settings.json').write_text('{"featureOverrides":{"mcp":false}}')
            help_result = subprocess.CompletedProcess([], 0, stdout=b'  --from-cli')
            with patch.object(updater.subprocess, 'run', return_value=help_result), \
                    patch.object(updater, 'install_while_stopped') as install, \
                    patch.object(updater.subprocess, 'check_output', return_value='{"appServerVersion":"0.174.0"}') as start:
                updater.update('codex', '0.174.0', directory)
                install.assert_called_once_with('codex')
                start.assert_called_once_with(
                    ['codex', '--disable', 'mcp', 'app-server', 'daemon', 'start'], text=True, timeout=60
                )
            self.assertFalse(pending.exists())
