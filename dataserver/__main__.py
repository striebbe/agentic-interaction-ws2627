"""python -m dataserver [--port PORT]: serve dataserver/data locally."""

import argparse
import sys

from dataserver import DATA, make_server


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="python -m dataserver",
        description=(
            "Serve the mock data in dataserver/data with the same endpoints "
            "as the data server on GitHub. Stop with Ctrl+C."
        ),
    )
    parser.add_argument("--port", type=int, default=8000, help="default: 8000")
    args = parser.parse_args()

    try:
        server = make_server(DATA, port=args.port)
    except OSError as e:
        print(f"Error: cannot listen on port {args.port}: {e}", file=sys.stderr)
        return 1
    port = server.server_address[1]
    print(f"Serving {DATA}. Stop with Ctrl+C.")
    print(f"DATA_BASE_URL=http://127.0.0.1:{port}/v1")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
