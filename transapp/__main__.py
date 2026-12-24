# SPDX-License-Identifier: AGPL-3.0-only
"""`python -m transapp [--config path]`: start the HTTP service from the config (config.toml / $TRANSAPP_CONFIG)."""
import argparse

from . import config, server


def main():
    ap = argparse.ArgumentParser(prog="transapp", description="Comic translation service (HTTP API + page).")
    ap.add_argument("--config", help="TOML file (default: $TRANSAPP_CONFIG, else config.toml in the repo)")
    a = ap.parse_args()
    server.run(config.load(a.config))


if __name__ == "__main__":
    main()
