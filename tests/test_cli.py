import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import monotonic

from tests.test_operation import FIXTURES, structured_initial


def test_same_cli_command_with_socket_provider(tmp_path):
    initial = FIXTURES / 'river-relief.txt'
    next_file = tmp_path / 'dispatch.txt'
    next_file.write_text('Dispatch will overload a Cargo Truck with 400 kg.\n', encoding='utf-8')
    extra = [{'anchor': 'Dispatch will overload', 'sender': 'Dispatch', 'proposals': [{
        'area': 'transport', 'action': 'trips', 'evidence': 'Cargo Truck with 400 kg',
        'record': {'vehicle': 'Cargo Truck', 'vehicle_kind': 'truck', 'cargo_kg': 400},
    }]}]
    expected = iter([(initial, structured_initial()), (next_file, extra)])

    class FakeProvider(BaseHTTPRequestHandler):
        def do_POST(self):
            path, extracted = next(expected)
            request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            assert request['messages'][-1]['content'].encode('utf-8') == path.read_bytes()
            assert self.path == '/v1/chat/completions'
            result = {'language': 'mixed', 'messages': extracted}
            body = json.dumps({'model': 'test-http-provider', 'usage': {'prompt_tokens': 40, 'completion_tokens': 5, 'total_tokens': 45},
                               'choices': [{'message': {'content': json.dumps(result)}}]}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), FakeProvider) as provider:
        running = Thread(target=provider.serve_forever, daemon=True)
        running.start()
        try:
            env = os.environ | {'RELIEFOPS_API_BASE_URL': f'http://127.0.0.1:{provider.server_port}/v1',
                                'RELIEFOPS_API_KEY': '', 'RELIEFOPS_DATABASE_PATH': str(tmp_path / 'cli.sqlite3'),
                                'RELIEFOPS_OUTPUT_PATH': str(tmp_path / 'exports')}
            for path, outcome, limit in ((initial, 'processed', 120), (next_file, 'rejected', 60)):
                started = monotonic()
                result = subprocess.run([sys.executable, '-m', 'backend.cli', str(path)], env=env,
                                        encoding='utf-8', capture_output=True, timeout=limit, check=True)
                wall = monotonic() - started
                cli_result, _ = json.JSONDecoder().raw_decode(result.stdout)
                assert cli_result['outcome'] == outcome
                trace_data = json.loads((tmp_path / 'exports' / 'full_trace.json').read_text(encoding='utf-8'))
                run = trace_data['runs'][-1]
                assert run['usage']['calls'] == 1 and run['duration_seconds'] < limit
                assert 'cumulative_usage' in result.stdout and '"model": "test-http-provider"' in result.stdout
                print(f"{run['kind']} | wall {wall:.2f}s | run {run['duration_seconds']:.2f}s | {run['usage']['calls']} simulated-provider attempt")
            assert trace_data['cumulative_usage']['reported_tokens']['total_tokens'] == 90
            assert trace_data['runs'][-1]['plan_version'] is None
        finally:
            provider.shutdown()
            running.join()
