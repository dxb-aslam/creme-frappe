import http.server
import threading

from creme import util


def test_http_head_reads_a_redirect_without_following_it():
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(308)
            self.send_header("Location", "https://127.0.0.1:1/")
            self.end_headers()

        def log_message(self, *a):
            pass

    s = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.handle_request, daemon=True).start()
    assert util.http_head(f"http://127.0.0.1:{s.server_port}/")["Location"] == "https://127.0.0.1:1/"
    s.server_close()
