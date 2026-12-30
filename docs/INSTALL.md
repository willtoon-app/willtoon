# Installing Willtoon on your own PC

Back to the [README](../README.md).

The one line for a fresh machine stands in the [README](../README.md#install-in-one-line). It checks for git and Python 3.12, 3.13 or 3.14 (for anything missing it prints the command that adds it and changes nothing; it needs no sudo or administrator rights and installs nothing system-wide), clones the app into a `willtoon` folder, runs the installer (step 2) and starts the app. In a clone, `./bootstrap.sh` does the same right there. Or step by step:

1. **Get the code:** `git clone https://github.com/willtoon-app/willtoon.git` (or download the ZIP and unpack it).
2. **One click:** Windows: double-click **`install.bat`**. Linux: run **`./install.sh`**. PowerShell: **`.\install.ps1`**. It also sets up the text finder: its model and a llama.cpp build that fits the machine (below). `--start` (PowerShell: `-Start`) starts the app at the end.
   It makes a Python environment in `.venv` with the app's packages, downloads every model, font and program file the
   app needs (list: [MODELS.md](MODELS.md)), checks each one's SHA-256, writes `config.toml`,
   and at the end shows a table of what is there and what is missing. If it stops (network, power), run it again:
   downloads continue where they stopped.
3. **Start:** Windows: **`start.bat`**. Linux: **`./start.sh`**. Then open **http://127.0.0.1:8190/**.

## What your PC needs

| | |
|---|---|
| Graphics card | An NVIDIA card and its driver. The text finder's model wants room beside the translator, so on a 12 GB card the translator model is stopped before the reading (as for the other models). The app was tested on a 12 GB card; there the translator model runs partly on the processor (`args = ["-ngl", "99", "--n-cpu-moe", "17"]` in `config.toml`, set by the installer for cards under 20 GB) and only one model is on the card at a time (`[gpu] exclusive = true`). With 24–48 GB all models can stay loaded (`exclusive = false`). |
| Memory (RAM) | The app waits for 10 GB of free RAM before it loads the translator model (`[gpu] min_free_ram_gb`). On the 12 GB test card the translator's server used about 15 GB (memory-mapped model file included). |
| Disk | 17.5 GB for the models, plus the text finder's model files (37.1 GB), plus llama.cpp for the translator (33 MB on Linux, 0.65 GB of downloads on Windows) and for the text finder (Linux: 229.8 MB + 594.4 MB of CUDA runtime for the official CUDA build, or 36.5 MB for the Vulkan build; a build compiled on the machine needs the CUDA toolkit, whose size was not measured; Windows: 375.6 MB, the runtime file is the same one the translator's build uses), plus the Python packages (torch with CUDA is the largest; not measured here). |
| Software | Python 3.12, 3.13 or 3.14. Linux: Ubuntu 22.04 or newer (glibc 2.34), the Vulkan loader for llama.cpp's Linux build (`sudo apt install libvulkan1`). git, for the one-line start. Only for a text-finder build compiled on the machine (Linux without the official CUDA build, e.g. Ubuntu 22.04): the CUDA toolkit 12.4 or newer, cmake and a C++ compiler. Optional: `pdftoppm`, `pdfinfo` and `pdfimages` (poppler) for .pdf uploads. The installer checks each and prints the command for anything missing. |

## The text finder's llama.cpp

The installer also fetches the finder's model files (Hugging Face `unsloth/Qwen4-35B-A3B-GGUF`, pinned by SHA-256) and a llama.cpp b12994 build. On Linux it picks the build that fits the machine:

1. llama.cpp's official CUDA 12.8 build, when the C library is new enough (glibc 2.38: Ubuntu 24.04 and newer) and the NVIDIA driver is 570 or newer;
2. otherwise, when the CUDA toolkit 12.4 or newer, cmake, git and a C++ compiler are installed, it compiles llama.cpp on the machine and copies the CUDA runtime libraries beside it (the path for Ubuntu 22.04: there the `cuda-toolkit-12-8` package from NVIDIA's repository is enough; the installer also finds the toolkit in `/usr/local/cuda` or `/usr/local/cuda-x.y`, with no PATH change);
3. otherwise llama.cpp's official Vulkan build, only as the last fallback: on our 12 GB test PC it was about a third slower per page, and on 1 of 9 test pages it missed most of the text (reproduced). The installer says so and prints the commands for the CUDA toolkit; with the toolkit installed, `./install.sh --finder-build source` replaces the Vulkan build.

On Windows it takes the official CUDA 12.4 build. To choose: `--finder-build cuda|vulkan|source|none` (PowerShell: `-FinderBuild`); `--no-finder` leaves the finder out. Each build is checked before it is used: it must show a real CUDA or Vulkan device. A build that fails leaves the old one working, and a switch replaces the build folder whole. A re-run fetches only what is missing, and the disk check counts only the missing files. By hand: `--finder-build source` compiles llama.cpp on the machine; for a llama.cpp of your own, set `[finder] stock_server_bin` and `stock_lib_dir` in `config.toml` (full paths; the finder was tested with b12994).

## More from the installer

More from the installer: `python tools/install.py --check` (check every file, download nothing),
`--list` (sizes, licences, pages), `--only <name>`, `--dest <models folder>`; `--help` lists all.
The app starts its own pieces: the page worker and the translator's `llama-server` (stopped again after 10 idle minutes).

## By hand

Copy `config.example.toml` to `config.toml` and set `[paths]` (the `models/` folder, the Python that has
torch) and `[llm]` (a local llama-server with a vision GGUF: `mode = "managed"`; or any OpenAI-style endpoint:
`mode = "external"`). Without the server, one project at a time:
`python -m transapp.headless new --options '{"src": "ja", "dst": "en"}' --run page1.png page2.png`.

## From another device, or behind a proxy

The app answers only at 127.0.0.1 / localhost. To open it from another device (`host = "0.0.0.0"` under `[server]`) or
through a reverse proxy, list those names in `[server] hosts`; the app's API refuses any other name (421).

## Keys and tokens

Keep the API token (`[server] token`) and the translator endpoint's key (`[llm] api_key`) out of `config.toml`: set
`TRANSAPP_SERVER_TOKEN` / `TRANSAPP_LLM_API_KEY` in the environment, or write the value alone into a file, `chmod 600` it
and name it as `token_file` / `api_key_file` (a path relative to `config.toml`'s folder; the app warns when other users can
read the file). A value written in `config.toml` itself still works; the log then says so once. An empty variable
counts as unset. The app gives neither value to the programs it starts (the page worker, the translator's server,
the link readers).
