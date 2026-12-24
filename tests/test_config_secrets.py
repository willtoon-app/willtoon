# SPDX-License-Identifier: AGPL-3.0-only
"""transapp/config.py: server.token and llm.api_key can come from the environment or from a file named in the config
(token_file / api_key_file, relative to the config's folder, a warning when other users can read it); a value written in
config.toml still works with a one-time warning; a named file that is missing or empty stops the start; an empty secret
variable counts as unset; a host beyond this computer without a token is warned about.
Made-up values only. Usage: <python> tests/test_config_secrets.py"""
import contextlib
import io
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, tmp_root  # noqa: E402
from transapp import config  # noqa: E402

check = Check()
root = tmp_root("config_")
posix = os.name != "nt"
for k in ("TRANSAPP_SERVER_TOKEN", "TRANSAPP_LLM_API_KEY", "TRANSAPP_SERVER_TOKEN_FILE", "TRANSAPP_LLM_API_KEY_FILE"):
    os.environ.pop(k, None)


def write(name, text, mode=0o600):
    p = os.path.join(root, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(p, mode)
    return p


def load(path, **kw):
    """-> (config, what went to the log)."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        cfg = config.load(path, **kw)
    return cfg, err.getvalue()


def refused(path, want, label):
    try:
        load(path)
        check(False, f"{label}: not refused")
    except ValueError as e:
        check(want in str(e), f"{label} ({e})")


# ---- the plain value still works, with one warning
config._warned.clear()
plain = write("plain.toml", '[server]\ntoken = "made-up-token-1"\n[llm]\napi_key = "made-up-key-1"\n', 0o644)
cfg, log = load(plain)
check(cfg["server"]["token"] == "made-up-token-1" and cfg["llm"]["api_key"] == "made-up-key-1", "plain values still work")
check("server.token is written as plain text" in log and "llm.api_key is written as plain text" in log,
      "a plain value: a warning that names the safer ways")
check(not posix or "can be read by other users: chmod 600" in log, "a config.toml with a secret that others can read: warned")
check("made-up-token-1" not in log and "made-up-key-1" not in log, "the warning never shows the value")
_, log2 = load(plain)
check(log2 == "", "the warning comes once per process")
config._warned.clear()
os.chmod(plain, 0o600)
_, log = load(plain)
check("plain text" in log and "can be read by other users" not in log, "a config.toml of mode 600: only the plain-text warning")

# ---- a file named in the config
config._warned.clear()
write("token.txt", "made-up-token-2\n")
write("key.txt", "made-up-key-2")
named = write("named.toml", '[server]\ntoken_file = "token.txt"\n[llm]\napi_key_file = "key.txt"\n', 0o644)
cfg, log = load(named)
check(cfg["server"]["token"] == "made-up-token-2" and cfg["llm"]["api_key"] == "made-up-key-2",
      "token_file / api_key_file: read relative to the config's folder, the line end dropped")
check(log == "", f"files of mode 600 and no secret in the config: no warning ({log.strip()})")
if posix:
    config._warned.clear()
    os.chmod(os.path.join(root, "token.txt"), 0o644)
    cfg, log = load(named)
    check(cfg["server"]["token"] == "made-up-token-2" and "server.token_file can be read by other users: chmod 600" in log,
          "a token file others can read: used, with a warning")
    os.chmod(os.path.join(root, "token.txt"), 0o600)
config._warned.clear()
both = write("both.toml", '[server]\ntoken = "made-up-token-old"\ntoken_file = "token.txt"\n')
cfg, log = load(both)
check(cfg["server"]["token"] == "made-up-token-2" and "both set: the file is used" in log, "token and token_file: the file wins")

# ---- the environment wins; a named file must be there and hold a value
config._warned.clear()
os.environ["TRANSAPP_SERVER_TOKEN"] = "made-up-token-env"
cfg, log = load(plain)
check(cfg["server"]["token"] == "made-up-token-env" and "server.token is written" not in log,
      "TRANSAPP_SERVER_TOKEN wins over the config's value")
cfg, _ = load(named)
check(cfg["server"]["token"] == "made-up-token-env", "TRANSAPP_SERVER_TOKEN wins over token_file")
del os.environ["TRANSAPP_SERVER_TOKEN"]
refused(write("gone.toml", '[server]\ntoken_file = "no-such-file.txt"\n'), "server.token_file cannot be read",
        "a token_file that is not there: the start stops (never an API without its token)")
write("empty.txt", "\n")
refused(write("empty.toml", '[llm]\napi_key_file = "empty.txt"\n'), "llm.api_key_file is empty", "an empty key file: the start stops")
cfg, _ = load(os.path.join(root, "gone.toml"), secrets=False)
check(cfg["server"]["token"] == "", "secrets=False (the installer): the files are not read")
cfg, log = load(os.path.join(root, "no-such-config.toml"))
check(cfg["server"]["token"] == "" and cfg["server"]["token_file"] == "" and log == "", "no config file: no token, no warning")

# ---- an empty variable counts as unset (Docker Compose / systemd give "" for a blank one): the named files are still used
config._warned.clear()
for k in ("TRANSAPP_SERVER_TOKEN", "TRANSAPP_LLM_API_KEY", "TRANSAPP_SERVER_TOKEN_FILE", "TRANSAPP_LLM_API_KEY_FILE"):
    os.environ[k] = ""
cfg, log = load(named)
check(cfg["server"]["token"] == "made-up-token-2" and cfg["llm"]["api_key"] == "made-up-key-2",
      "empty TRANSAPP_SERVER_TOKEN / TRANSAPP_LLM_API_KEY (and _FILE): token_file / api_key_file still used")
for k in ("TRANSAPP_SERVER_TOKEN", "TRANSAPP_LLM_API_KEY", "TRANSAPP_SERVER_TOKEN_FILE", "TRANSAPP_LLM_API_KEY_FILE"):
    del os.environ[k]
# ... for every key, not only the secrets: an empty host is not "every interface", an empty switch is not "off"
config._warned.clear()
for k in ("TRANSAPP_SERVER_HOST", "TRANSAPP_LINKS_BROWSER_SANDBOX", "TRANSAPP_FEATURES_LINKS"):
    os.environ[k] = ""
os.environ["TRANSAPP_SERVER_TOKEN"] = "   "   # blank (spaces only) counts as unset too: token_file is used
cfg, log = load(named)
check(cfg["server"]["host"] == "127.0.0.1" and cfg["features"]["links"] is True
      and "reachable" not in log and "sandbox" not in log,
      "empty TRANSAPP_SERVER_HOST / _LINKS_BROWSER_SANDBOX / _FEATURES_LINKS: the defaults stay (127.0.0.1, sandbox on)")
check(cfg["server"]["token"] == "made-up-token-2", "a blank TRANSAPP_SERVER_TOKEN (spaces only): token_file still used")
for k in ("TRANSAPP_SERVER_HOST", "TRANSAPP_LINKS_BROWSER_SANDBOX", "TRANSAPP_FEATURES_LINKS", "TRANSAPP_SERVER_TOKEN"):
    del os.environ[k]
refused(write("nohost.toml", '[server]\nhost = ""\n'), "server.host is empty", "host = \"\" in the file: the start stops")

# ---- a server others can reach without a token: a warning at start
config._warned.clear()
cfg, log = load(write("open.toml", '[server]\nhost = "0.0.0.0"\n'))
check(cfg["server"]["token"] == "" and "reachable from other computers" in log and "no server.token is set" in log,
      "host beyond this computer and no token: a warning at start")
config._warned.clear()
_, log = load(write("open_tok.toml", '[server]\nhost = "0.0.0.0"\ntoken_file = "token.txt"\n'))
check("reachable from other computers" not in log, f"host beyond this computer with a token: no such warning ({log.strip()})")
config._warned.clear()
_, log = load(write("local6.toml", '[server]\nhost = "::1"\n'))
check(log == "", "host ::1 and no token: no warning")

check.done()
