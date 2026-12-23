import http.server, platform, subprocess, sys, tempfile, threading
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "text/html")
        if self.path.startswith("/set?"):
            self.send_header("Set-Cookie", self.path[5:].rstrip("=") + "=1; HttpOnly; Path=/; SameSite=Lax; Max-Age=600")
        self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start()
with tempfile.TemporaryDirectory() as d:
    subprocess.run(["xcrun", "swiftc", "-module-cache-path", d + "/c", sys.argv[1], "-o", d + "/probe"], check=True, stderr=subprocess.DEVNULL)
    print("macOS", platform.mac_ver()[0], flush=True)
    sys.exit(subprocess.run([d + "/probe", f"http://127.0.0.1:{s.server_port}/", *sys.argv[2:]], timeout=150).returncode)
