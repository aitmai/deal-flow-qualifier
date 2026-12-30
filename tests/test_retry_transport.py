"""Check the actual SDK's request count using a local HTTP server, not a model."""
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

import anthropic

with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key-not-real"}):
    from agents import qualifier


class RetryTransportTests(unittest.TestCase):
    def run_requests(self, invalid_first):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                if invalid_first and len(requests) == 1:
                    payload = {
                        "id": "msg_test", "type": "message", "role": "assistant",
                        "model": "claude-sonnet-4-6", "stop_reason": "end_turn",
                        "usage": {"input_tokens": 1, "output_tokens": 1},
                        "content": [{"type": "text", "text": json.dumps({"scores": {"team": 8}})}],
                    }
                    self.send_response(200)
                else:
                    payload = {"type": "error", "error": {"type": "overloaded_error", "message": "Unavailable"}}
                    self.send_response(503)
                data = json.dumps(payload).encode()
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with anthropic.Anthropic(
                    api_key="test-key-not-real", max_retries=qualifier.client.max_retries,
                    base_url=f"http://127.0.0.1:{server.server_port}", timeout=2,
                ) as sdk, patch.object(qualifier, "client", sdk):
                    result = qualifier.qualify_deal({"company": "Example"})
            finally:
                server.shutdown()
                thread.join(timeout=2)
        return requests, result

    def test_initial_service_failure_does_not_trigger_hidden_sdk_retries(self):
        requests, result = self.run_requests(False)
        self.assertEqual(len(requests), 1)
        self.assertEqual(result["verdict"], "ERROR")

    def test_failed_repair_stops_after_two_actual_http_requests(self):
        requests, result = self.run_requests(True)
        self.assertEqual(len(requests), 2)
        self.assertEqual(result["verdict"], "NEEDS_REVIEW")
        self.assertEqual(result["scores"], {"team": 8})
        self.assertIsNone(result["total_score"])


if __name__ == "__main__":
    unittest.main()
