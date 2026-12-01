"""Serve the website and its seed catalog with browser caching disabled."""

from __future__ import annotations

import argparse
import functools
import http.server
from pathlib import Path
from urllib.parse import urlsplit

from src.website.catalog import CATALOG_PATH

WEB_ROOT = Path(__file__).resolve().parent


class NoCacheHandler(http.server.SimpleHTTPRequestHandler):

    def translate_path(self, path: str) -> str:
        if urlsplit(path).path == "/catalog.products.json":
            return str(CATALOG_PATH)
        return super().translate_path(path)

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        super().end_headers()

    def log_message(self, fmt: str, *args) -> None:
        if len(args) > 1 and str(args[1]).startswith(("4", "5")):
            super().log_message(fmt, *args)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8081,
                        help="cổng lắng nghe (mặc định 8081)")
    parser.add_argument("--root", type=Path, default=WEB_ROOT,
                        help="thư mục gốc phục vụ (mặc định src/website/web)")
    args = parser.parse_args()

    root = args.root.resolve()
    if not root.is_dir():
        raise SystemExit(f"Khong tim thay thu muc goc: {root}")

    handler = functools.partial(NoCacheHandler, directory=str(root))

    with http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler) as httpd:
        print(f"Web demo: http://127.0.0.1:{args.port}/  (root: {root})")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nDa dung web server.")


if __name__ == "__main__":
    main()
