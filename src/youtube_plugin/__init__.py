"""youtube-plugin: a personal YouTube MCP server.

  youtube-plugin            run the MCP server (stdio)
  youtube-plugin login [--client-secret PATH]   sign in to YouTube in the browser
"""

import argparse


def main() -> None:
    p = argparse.ArgumentParser(prog="youtube-plugin")
    sub = p.add_subparsers(dest="cmd")
    lg = sub.add_parser("login", help="sign in to YouTube in the browser")
    lg.add_argument("--client-secret", help="OAuth client JSON downloaded from Google Cloud (copied into the config dir)")
    sub.add_parser("serve", help="run the MCP server over stdio (default)")
    args = p.parse_args()
    if args.cmd == "login":
        from .auth import login

        print(f"Signed in. Token saved to {login(args.client_secret)}")
    else:
        from .server import run

        run()
