# SPDX-License-Identifier: AGPL-3.0-only
"""Pack the browser extension (extension/) for its store: one zip, the same bytes from the same files.

    python tools/make_extension.py --out DIR                 for Firefox: the folder as it is
    python tools/make_extension.py --out DIR --for chrome    for Chrome: the same scripts, its form of the manifest
    python tools/make_extension.py --out DIR --for edge      for Microsoft Edge: the same as for Chrome but for the quoted words

The scripts are the same for all. What differs: names in the manifest (menus / contextMenus, a background script / a service
worker), Portuguese, which Chrome keeps under two names, and the words our small page quotes from the browser's own question
(Firefox: "access your data", Chrome: "read and change your data"; Edge has translated it anew). Python standard library only.
"""
import argparse
import json
import os
import re
import sys
import zipfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
EXT = os.path.join(REPO, "extension")
KINDS = (".js", ".json", ".html", ".css", ".png")


# What Chrome 151 itself says when it asks for one website ("Read and change your data on …"), without the website's name.
CHROME_SAYS = {
    "de": "Eigene Daten auf … lesen und ändern", "en": "read and change your data", "es": "Leer y modificar tus datos",
    "fr": "Lire et modifier vos données", "id": "Membaca dan mengubah data Anda", "it": "Leggere e modificare i tuoi dati",
    "ja": "自分のデータの読み取りと変更", "ko": "데이터를 읽고 변경", "pl": "Odczytywanie i modyfikowanie Twoich danych",
    "pt_BR": "Ler e alterar seus dados", "pt_PT": "Ler e alterar os seus dados", "ru": "Просмотр и изменение данных",
    "uk": "Читати та змінювати свої дані", "vi": "Đọc và thay đổi dữ liệu của bạn", "zh_CN": "读取和更改您在…上的数据",
    "zh_TW": "讀取以及變更你在…的資料",
}
# ... and Edge 145, where it says it in other words than Chrome.
EDGE_SAYS = {**CHROME_SAYS,
    "de": "Ihre Daten auf … lesen und ändern", "es": "Lee y cambia tus datos", "id": "Baca dan ubah data Anda", "it": "Leggi e modifica i tuoi dati",
    "ja": "データの読み取りと変更", "ko": "사용자의 데이터 읽기 및 변경", "pl": "Odczytywanie i zmienianie danych", "ru": "Чтение и изменение данных",
    "uk": "Читати та змінювати ваші дані", "zh_CN": "读取和更改…上你的数据", "zh_TW": "讀取並變更您的資料",
}


def files():
    """{path in the zip: bytes} of the folder; a file of another kind stops the run."""
    out = {}
    for d, _, names in os.walk(EXT):
        for n in names:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, EXT).replace(os.sep, "/")
            if not n.endswith(KINDS) or n.startswith("."):
                sys.exit("not a file of the extension: " + rel)
            with open(p, "rb") as f:
                out[rel] = f.read()
    return out


def for_chrome(out, words):
    m = json.loads(out["manifest.json"])
    m["permissions"] = ["contextMenus" if x == "menus" else x for x in m["permissions"]]
    m["background"] = {"service_worker": "background.js"}   # (it loads picture.js itself)
    del m["browser_specific_settings"]
    m["minimum_chrome_version"] = "116"
    out["manifest.json"] = (json.dumps(m, ensure_ascii=False, indent=2) + "\n").encode()
    pt = out.pop("_locales/pt/messages.json")
    out["_locales/pt_BR/messages.json"] = out["_locales/pt_PT/messages.json"] = pt
    for lang, says in words.items():
        name = f"_locales/{lang}/messages.json"
        t = json.loads(out[name])
        t["askText"]["message"], n = re.subn(r"([“„«「]\s?)[^“”„«»「」]+?(\s?[”“»」])", lambda q: q[1] + says + q[2], t["askText"]["message"])
        if n != 1:
            sys.exit(f"{name}: the browser's words stand there once, in quotation marks ({n})")
        out[name] = (json.dumps(t, ensure_ascii=False, indent=2) + "\n").encode()
    if {n.split("/")[1] for n in out if n.startswith("_locales/")} != set(words):
        sys.exit("a language without the words of the browser's question")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True, help="the folder for the zip")
    ap.add_argument("--for", dest="store", choices=("firefox", "chrome", "edge"), default="firefox")
    a = ap.parse_args()
    out = files()
    version = json.loads(out["manifest.json"])["version"]
    if a.store != "firefox":
        out = for_chrome(out, EDGE_SAYS if a.store == "edge" else CHROME_SAYS)
    os.makedirs(a.out, exist_ok=True)
    to = os.path.join(a.out, f"willtoon-manga-translator-{version}-{a.store}.zip")
    with zipfile.ZipFile(to, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for n in sorted(out):
            i = zipfile.ZipInfo(n, (2020, 1, 1, 0, 0, 0))
            i.compress_type, i.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            z.writestr(i, out[n])
    print(f"{to}: {len(out)} files, {os.path.getsize(to)} bytes")


if __name__ == "__main__":
    main()
