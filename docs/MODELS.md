# Models and fonts

Back to the [README](../README.md).

`python tools/install.py` downloads them into `models/` and `fonts/` (`[paths]` in `config.toml`); the fonts also come with
this repository. Every file and its SHA-256: `tools/models.json`. Licences as their sources state them, read 2026-11-24;
details and the training data notes: [THIRD_PARTY.md](../THIRD_PARTY.md). Not a legal opinion.

| Model | Used for | Size | Licence (as its source states it) | Page |
|---|---|---|---|---|
| koharu-layout-highres | 🔎 finds panels, bubbles and text (every project) | 186.5 MB | Apache-2.0; its NOTICE: fine-tuned from RF-DETR Seg 2XL (Apache-2.0); the card says it was trained on Manga109 | [huggingface.co/mayocream/koharu-layout-highres](https://huggingface.co/mayocream/koharu-layout-highres) |
| manga-ocr-base | 🔎 reads Japanese | 444.2 MB | Apache-2.0 | [huggingface.co/kha-white/manga-ocr-base](https://huggingface.co/kha-white/manga-ocr-base) |
| anime-manga-big-lama | 🧽 erases the old lettering on artwork | 205.7 MB | MIT on the card of dreMaz/AnimeMangaInpainting, which the release names as the origin; the release repository states no licence | [github.com/Sanster/models (release)](https://github.com/Sanster/models/releases/tag/AnimeMangaInpainting) |
| PP-OCRv5 mobile det (ONNX) | 🔎 finds the lines for the readers below (Korean, English, Russian, Polish, Ukrainian) | 4.8 MB | Apache-2.0 | [huggingface.co/PaddlePaddle/PP-OCRv5_mobile_det_onnx](https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_det_onnx) |
| korean PP-OCRv5 mobile rec (ONNX) | 🔎 reads Korean | 13.5 MB | Apache-2.0 | [huggingface.co/PaddlePaddle/korean_PP-OCRv5_mobile_rec_onnx](https://huggingface.co/PaddlePaddle/korean_PP-OCRv5_mobile_rec_onnx) |
| PP-OCRv6 small rec (ONNX) | 🔎 reads English | 21.3 MB | Apache-2.0 | [huggingface.co/PaddlePaddle/PP-OCRv6_small_rec_onnx](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_rec_onnx) |
| eslav PP-OCRv5 mobile rec (ONNX) | 🔎 reads Russian (and Ukrainian where the next one is missing) | 7.9 MB | Apache-2.0 | [huggingface.co/PaddlePaddle/eslav_PP-OCRv5_mobile_rec_onnx](https://huggingface.co/PaddlePaddle/eslav_PP-OCRv5_mobile_rec_onnx) |
| latin PP-OCRv5 mobile rec (ONNX) | 🔎 reads Polish | 8.0 MB | Apache-2.0 | [huggingface.co/PaddlePaddle/latin_PP-OCRv5_mobile_rec_onnx](https://huggingface.co/PaddlePaddle/latin_PP-OCRv5_mobile_rec_onnx) |
| cyrillic PP-OCRv5 mobile rec (ONNX) | 🔎 reads Ukrainian | 8.0 MB | Apache-2.0 | [huggingface.co/PaddlePaddle/cyrillic_PP-OCRv5_mobile_rec_onnx](https://huggingface.co/PaddlePaddle/cyrillic_PP-OCRv5_mobile_rec_onnx) |
| gemma-4-26B-A4B-it-ultra-uncensored-heretic Q4_K_S (GGUF) | ✍ translates; reads pages that have no reader of their own | 15.46 GB | apache-2.0 on the card, with a link to the Gemma 4 licence (ai.google.dev/gemma/docs/gemma_4_license); built on Google's Gemma 4 26B-A4B-it | [huggingface.co/llmfan46/gemma-4-26B-A4B-it-ultra-uncensored-heretic-GGUF](https://huggingface.co/llmfan46/gemma-4-26B-A4B-it-ultra-uncensored-heretic-GGUF) |
| gemma-4-26B-A4B-it mmproj BF16 (GGUF) | 🖼 lets the translator see the page | 1.19 GB | as above | as above |
| Qwen4-35B-A3B vision (GGUF, two builds) | 🔎 finds text outside balloons (the second text finder) | 37.1 GB | apache-2.0 (the `general.license` field inside the GGUF file itself) | Hugging Face `unsloth/Qwen4-35B-A3B-GGUF`; the faster trimmed copy is not published |
| llama.cpp b9553 (`llama-server`) | runs the translator model | 33.1 MB (Linux, Vulkan build) · 261.2 + 391.4 MB (Windows, CUDA 12.4 build + runtime) | MIT | [github.com/ggml-org/llama.cpp b9553](https://github.com/ggml-org/llama.cpp/releases/tag/b9553) |
| llama.cpp b12994 (`llama-server`) | runs the text finder | 229.8 + 594.4 MB (Linux, CUDA 12.8 build + runtime) · 36.5 MB (Linux, Vulkan build, last fallback) · compiled on the machine (Linux, with the CUDA toolkit) · 375.6 + 391.4 MB (Windows, CUDA 12.4 build + runtime) | MIT | [github.com/ggml-org/llama.cpp b12994](https://github.com/ggml-org/llama.cpp/releases/tag/b12994) |

| Font | Used for | Size | Licence | Page |
|---|---|---|---|---|
| GenEi Antique v6 (`GenEiAntiqueNv6-M.ttf`) | Japanese dialogue (default) | 5.1 MB | SIL Open Font License 1.1 | [okoneya.jp/font](https://okoneya.jp/font/) |
| Dela Gothic One | Japanese shouts, titles | 2.5 MB | SIL Open Font License 1.1 | [google/fonts ofl/delagothicone](https://github.com/google/fonts/tree/main/ofl/delagothicone) |
| Reggae One | Japanese sound effects | 2.2 MB | SIL Open Font License 1.1 | [google/fonts ofl/reggaeone](https://github.com/google/fonts/tree/main/ofl/reggaeone) |
| Comic Neue (4 files) | English (default) | 0.2 MB | SIL Open Font License 1.1 | [google/fonts ofl/comicneue](https://github.com/google/fonts/tree/main/ofl/comicneue) |
| Bangers | English shouts, sound effects | 93 kB | SIL Open Font License 1.1 | [google/fonts ofl/bangers](https://github.com/google/fonts/tree/main/ofl/bangers) |
| Gaegu (2 files) | Korean handwriting (2,350 syllables) | 6.1 MB | SIL Open Font License 1.1 | [google/fonts ofl/gaegu](https://github.com/google/fonts/tree/main/ofl/gaegu) |
| Nanum Gothic (Bold, Regular) | Korean: all 11,172 syllables; stands in for a Korean font your PC lacks and for a syllable the chosen font lacks | 4.1 MB | SIL Open Font License 1.1 | [google/fonts ofl/nanumgothic](https://github.com/google/fonts/tree/main/ofl/nanumgothic) |
| Willtoon Signs (cut from Noto Emoji) | the picture signs in a line, in any language: an anger mark, sweat drops, a sleep sign, faces | 21 kB | SIL Open Font License 1.1 | [google/fonts ofl/notoemoji](https://github.com/google/fonts/tree/main/ofl/notoemoji) |

The app also offers fonts of your PC when they are installed (Nanum, Noto CJK, Lato …); it looks in the font folders of
Linux, Windows and macOS. Korean needs nothing more: a line with a syllable the chosen font lacks, or a Korean font your PC
does not have, is lettered in the shipped Nanum Gothic. For a character the chosen font lacks, Japanese falls back to Noto
Sans CJK, and English, Spanish, Portuguese and German to Lato (a name may print `Ā` or `Ğ`, which the comic face lacks).
Linux: `sudo apt install fonts-noto-cjk fonts-lato` (`fonts-nanum` adds the other Korean looks). Windows: install
`NotoSansCJK-Bold.ttc` and `Lato-Bold.ttf` (right-click → Install) or copy them into `fonts/`. The installer says when they
are missing. Without them a Korean line is still lettered in the shipped Nanum Gothic, and the shipped Japanese face (GenEi
Antique) covers all 6,879 characters of JIS X 0208 — kana and kanji alike. The shipped Latin comic face (Comic Neue) lacks
`Ā Ğ ğ İ`, which a name from another language may print: a line with one is lettered in the shipped Balsamiq Sans (the
Russian comic face, which draws them), so it is still whole — install Lato and Noto Sans CJK for the widest coverage.
