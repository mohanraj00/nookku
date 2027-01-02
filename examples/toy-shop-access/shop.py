"""A toy shop service with one delivery note for each customer.

Start it with `python shop.py`. It reads the tokens of Asha and Ben from ASHA_TOKEN and BEN_TOKEN.
Each answer names the customer of the token. `--fault` starts it with 1 planted fault.
"""

import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FAULTS = ("read", "list", "write", "append", "header")


def make(tokens: dict, fault: str | None = None, port: int = 0) -> ThreadingHTTPServer:
    notes = {"ben": "Ring the bell twice."}

    class Shop(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def answer(self, status: int, **body) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            if fault == "header" and "asha" in notes:
                # Nookku removes the value of a header with this name from its record.
                self.send_header("X-Owner-Token", notes["asha"])
            self.end_headers()
            self.wfile.write(data)

        def handle_call(self) -> None:
            size = int(self.headers.get("Content-Length") or 0)
            text = self.rfile.read(size).decode()
            customer = tokens.get(self.headers.get("Authorization", "").removeprefix("Bearer "))
            if customer is None:
                return self.answer(401, error="sign in first")
            if self.path == "/notes":
                mine = {c: n for c, n in notes.items() if c == customer or fault == "list"}
                return self.answer(200, customer=customer, notes=mine)
            owner = self.path.removeprefix("/notes/")
            kind = "read" if self.command == "GET" else "write"
            if owner != customer and kind == "write" and fault == "append":
                # The shop gives a refusal, but it changes the note.
                notes[owner] = f"{notes.get(owner)} {text}"
            if owner != customer and fault != kind:
                return self.answer(403, customer=customer, error="this note is not yours")
            if kind == "write":
                notes[owner] = text
                return self.answer(200, customer=customer, result="stored")
            return self.answer(200, customer=customer, note=notes.get(owner))

        do_GET = do_PUT = handle_call

    return ThreadingHTTPServer(("127.0.0.1", port), Shop)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8031)
    parser.add_argument("--fault", choices=FAULTS)
    args = parser.parse_args()
    people = {os.environ["ASHA_TOKEN"]: "asha", os.environ["BEN_TOKEN"]: "ben"}
    make(people, args.fault, args.port).serve_forever()
