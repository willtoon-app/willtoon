# Text outside balloons: the second text finder

Back to the [README](../README.md).

Besides the speech bubbles and captions, a second text finder looks over the whole page for lettering drawn straight on
the artwork: signs, labels on objects, writing on clothes, text on screens. Each piece it finds is read, translated and
lettered like a caption, so a shop sign or a note on a wall is translated too instead of being left in the source
language. Vertical text in the artwork is read too. Sound effects it finds stay as drawn unless **Also translate sound
effects** is on (off by default); untick *keep original* on one in the lines list to translate it after all.

A Qwen4-35B-A3B vision model does the finding, page by page: where the faster trimmed copy is installed it looks first and the full model looks again
at only the pages it doubts; otherwise the full model looks at every page, which is slower. The translator model then copies the text of the pieces
found, as written, from the page with the pieces numbered and a close-up of each (in our side-by-side test it copied the letters more faithfully than the finder model);
`reader = "finder"` in config.toml's `[finder]` section keeps the finder model's own reading instead. The usual translator, eraser and letterer follow.

It is **on by default** in every build: the app on your own PC. The finder
looks for text on the whole page and does not depend on the balloons being found first.

**It needs** the finder's own model files (37.1 GB on disk, from Hugging Face `unsloth/Qwen4-35B-A3B-GGUF`; our own builds use a faster trimmed copy that is not published) and enough graphics card memory
to hold them beside the translator; on a card with too little free memory the app stops the translator model before the
reading, the same way it already does for the other models.

**It is slower.** Measured on our 12 GB test PC, a project takes almost twice as long: about 50 seconds per page against
about 28 with the finder off, model loading included. These figures were measured with the faster trimmed copy, which is not published; with the full model alone the finder step takes longer (not measured). The translator model's copying of the pieces found adds about 20 seconds per page on top (measured on the same PC over 24 test pages, the model already loaded); `reader = "finder"` skips it.

**To switch it off:** in a project, untick **Find text outside balloons too (signs, clothes, sound effects)** in ⚙ Settings
(the hint under it says *Slower: a second model looks at every page*). A project keeps the choice it was started with; the
switch is also stored with the project as `finder`. On a machine, `[finder] on = false` in `config.toml` turns the finder
off for every project. Off means the older path: the speech balloons and captions are read and translated as before, and
lettering drawn on the artwork stays as it is.

**When the older reading is used:** only when the finder gives no answer, when it gives an empty answer on a page where
the app found text, when a model server is down, or when the model files are missing — in each case the app says so in
plain words.

**What it does not do:** very stylised sound effects can still be missed, and on a graphics card with little memory it is
slower still.
