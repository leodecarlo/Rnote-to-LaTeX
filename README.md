# Rnote to LaTeX 2.3.1

Export handwritten pages from Rnote as a self-contained `.tex` file and an A4 PDF on Windows.

## Standards for editable exports

- Preserve the original language, wording, notation, hints and intermediate steps.
- Correct only clear typos and scientific errors, without adding editorial notes.
- In **Checked + TikZ**, redraw diagrams when possible and retain unclear details as original strokes or images.
- Keep the original page orientation and group each exercise with its solution when both fit at 13 pt or larger.

## Export modes

| Export mode | What you get |
| --- | --- |
| **Handwritten pages** | Page images embedded in LaTeX. Works offline. |
| **Editable LaTeX** | Editable text and equations with diagrams cropped from the original pages. |
| **Checked + TikZ** | Editable text and equations with diagrams redrawn in TikZ where possible. |

## Quick start

1. Install Python with Tkinter and a LaTeX distribution such as TeX Live. Make sure `python` and `pdflatex` are on your `PATH`, then run `python -m pip install Pillow`.
2. [Download the ZIP](https://github.com/Apps-and-Tweaks/Rnote-to-LaTeX/archive/refs/heads/main.zip), extract it and run `Open Rnote to LaTeX.cmd`.
3. Open a `.rnote` file, choose a mode and click **Export .tex + .pdf…**.

Both editable modes require a signed-in Codex CLI. With your approval, the app sends each page image and up to two previous transcriptions to OpenAI. Check equations, units and diagrams against your notes.
