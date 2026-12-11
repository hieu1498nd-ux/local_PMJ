#!/usr/bin/env python3
"""Direct CLI launcher for local_PMJ: starts the offline server and opens the UI."""

import argparse
import threading
import webbrowser

from server import start_server


def main() -> None:
    parser = argparse.ArgumentParser(description="Launch local_PMJ offline data analysis app")
    parser.add_argument("--port", type=int, default=8765, help="Localhost port (0 for ephemeral)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    args = parser.parse_args()

    httpd, actual_port = start_server(port=args.port, print_port=False)
    url = f"http://127.0.0.1:{actual_port}/"
    print(f"local_PMJ running offline at {url}", flush=True)
    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down local_PMJ...")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
