from __future__ import annotations

import importlib
import os
import queue
import sys
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

import rnote_latex_backend as backend
import rnote_renderer
import rnote_job as job
import rnote_review as tikz


WINDOW_TITLE = "Rnote to LaTeX 2.3.1"
ICON = Path(__file__).with_name("Rnote-TeX.ico")
BACKGROUND = "#eef2ee"
PAPER = "#fcfdfb"
INK = "#162923"
SECONDARY = "#496058"
ACCENT = "#19614d"
CANVAS = "#dce5df"


class App:
    def __init__(self, root):
        self.root = root
        self.root.title(WINDOW_TITLE)
        self.root.geometry("1110x750")
        self.root.minsize(780, 660)
        self.root.configure(bg=BACKGROUND)
        self.logo = None
        if ICON.is_file():
            try:
                with Image.open(ICON) as artwork:
                    self.icons = [ImageTk.PhotoImage(artwork.ico.getimage((n, n)), master=root)
                                  for n in (16, 24, 32, 48, 64, 128, 256)]
                self.root.iconphoto(True, *self.icons)
                self.logo = self.icons[4]
            except (OSError, tk.TclError, AttributeError):
                pass

        self.tasks = queue.Queue()
        self.archive = None
        self.source = None
        self.pages = []
        self.transcriptions = {}
        self.tikz_pages = {}
        self.ink = {}
        self.stop_event = threading.Event()
        self.closing = False
        self.started_at = 0
        self.clock_value = ""
        self.poll_id = None
        self.index = 0
        self.resizing = None
        self.image = None
        self.busy = False
        self.latest_output = None
        self.latest_pdf = None

        self.mode = tk.StringVar(value="tikz")
        self.filename = tk.StringVar(value="No sheet selected")
        self.page_label = tk.StringVar(value="No pages")
        self.status = tk.StringVar(value="Open an Rnote sheet to begin.")
        self._styles()
        self._layout()
        self._update_controls()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Control-o>", lambda _event: self.pick_source())
        self.root.bind("<Escape>", lambda _event: self.stop())
        self.poll_id = self.root.after(70, self._poll_tasks)

    def _styles(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background=BACKGROUND)
        style.configure("Paper.TFrame", background=PAPER)
        style.configure("TLabel", background=BACKGROUND, foreground=INK, font=("Segoe UI", 10))
        style.configure("Headline.TLabel", font=("Segoe UI Semibold", 27))
        style.configure("Subtle.TLabel", foreground=SECONDARY)
        style.configure("Paper.TLabel", background=PAPER)
        style.configure("Section.TLabel", background=PAPER, font=("Segoe UI Semibold", 12))
        style.configure("Caption.TLabel", background=PAPER, foreground=SECONDARY, font=("Segoe UI", 9))
        style.configure("TButton", padding=(13, 7), font=("Segoe UI Semibold", 10),
                        foreground=INK, background=PAPER, bordercolor="#c5d1c9", lightcolor=PAPER,
                        darkcolor=PAPER, focuscolor=ACCENT)
        style.map("TButton", background=[("active", "#e2ece4"), ("disabled", BACKGROUND)],
                  foreground=[("disabled", "#698076")])
        style.configure("Action.TButton", background=ACCENT, foreground="#ffffff",
                        lightcolor=ACCENT, darkcolor=ACCENT, bordercolor=ACCENT, padding=(12, 10))
        style.map("Action.TButton", background=[("disabled", "#dce7df"), ("active", "#124837")],
                  foreground=[("disabled", "#698076"), ("!disabled", "#ffffff")])
        style.configure("Stop.TButton", background="#fff4e8", foreground="#94370f",
                        bordercolor="#d18d6f", padding=(15, 6))
        style.map("Stop.TButton", background=[("active", "#ffe4ca")])
        style.configure("TRadiobutton", background=PAPER, foreground=INK, font=("Segoe UI Semibold", 10),
                        indicatorcolor="#ffffff", focuscolor=ACCENT, padding=(0, 3))
        style.map("TRadiobutton", background=[("active", PAPER)],
                  indicatorcolor=[("selected", ACCENT)])
        style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=CANVAS,
                        bordercolor=CANVAS, lightcolor=ACCENT, darkcolor=ACCENT)

    def _layout(self):
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)

        header = ttk.Frame(self.root, padding=(26, 13, 26, 13))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        if self.logo:
            ttk.Label(header, image=self.logo).grid(row=0, column=0, rowspan=2, padx=(0, 15))
        ttk.Label(header, text="Rnote → TeX", style="Headline.TLabel").grid(row=0, column=1, sticky="w")
        ttk.Label(header, text="LaTeX and PDF in the original page orientation.", style="Subtle.TLabel").grid(
            row=1, column=1, pady=(0, 1), sticky="w"
        )
        self.open_button = ttk.Button(header, text="Open Rnote…", command=self.pick_source)
        self.open_button.grid(row=0, column=2, rowspan=2, sticky="e")

        workspace = ttk.Frame(self.root, padding=(26, 0, 26, 0))
        workspace.grid(row=1, column=0, sticky="nsew")
        workspace.columnconfigure(0, weight=1)
        workspace.rowconfigure(0, weight=1)

        preview = ttk.Frame(workspace, style="Paper.TFrame", padding=12)
        preview.grid(row=0, column=0, padx=(0, 14), sticky="nsew")
        preview.columnconfigure(0, weight=1)
        preview.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(preview, bg=CANVAS, highlightthickness=0, width=320, height=265)
        self.canvas.grid(sticky="nsew")
        self.canvas.bind("<Configure>", self._queue_preview)

        navigation = ttk.Frame(preview, style="Paper.TFrame", padding=(0, 9, 0, 0))
        navigation.grid(row=1, column=0, sticky="ew")
        navigation.columnconfigure(1, weight=1)
        self.previous = ttk.Button(navigation, text="Previous", command=lambda: self.show_page(-1))
        self.previous.grid(row=0, column=0, sticky="w")
        ttk.Label(navigation, textvariable=self.page_label, style="Caption.TLabel").grid(row=0, column=1)
        self.next = ttk.Button(navigation, text="Next", command=lambda: self.show_page(1))
        self.next.grid(row=0, column=2, sticky="e")

        options = ttk.Frame(workspace, style="Paper.TFrame", padding=(16,12))
        options.grid(row=0, column=1, sticky="ns")
        options.columnconfigure(0, weight=1, minsize=235)
        options.rowconfigure(11, weight=1)
        ttk.Label(options, text="Source sheet", style="Section.TLabel").grid(row=0, sticky="w")
        ttk.Label(options, textvariable=self.filename, style="Caption.TLabel", wraplength=235).grid(
            row=1, sticky="w", pady=(3, 10)
        )
        ttk.Separator(options).grid(row=2, sticky="ew")
        ttk.Label(options, text="Export as", style="Section.TLabel").grid(row=3, sticky="w", pady=(9, 3))
        def mode_button(row, value, title, caption):
            button = ttk.Radiobutton(options, text=title, variable=self.mode, value=value)
            button.grid(row=row, sticky="w")
            ttk.Label(options, text=caption, style="Caption.TLabel", wraplength=215).grid(
                row=row+1, sticky="w", padx=(19,0), pady=(0,6))
            return button
        self.vector = mode_button(4, "tikz", "Checked + TikZ",
                                  "Fix typos and clear scientific errors. Redraw diagrams without extra notes.")
        self.editable = mode_button(6, "editable", "Editable LaTeX",
                                    "Check the text and maths. Embed original diagram images in the .tex.")
        self.facsimile = mode_button(8, "facsimile", "Handwritten pages",
                                     "Embed unchanged pages offline.")
        self.export = ttk.Button(options, text="Export .tex + .pdf…", style="Action.TButton", command=self.pick_destination)
        self.export.grid(row=10, sticky="ew", pady=(8, 3))
        self.open_pdf = ttk.Button(options, text="Open PDF", command=self.open_output_pdf)
        self.open_pdf.grid(row=12, sticky="ew", pady=(6, 0))
        self.open_output = ttk.Button(options, text="Open output folder", command=self.open_output_folder)
        self.open_output.grid(row=13, sticky="ew", pady=(6, 0))

        footer = ttk.Frame(self.root, padding=(26, 11, 26, 13))
        footer.grid(row=2, column=0, sticky="ew")
        footer.columnconfigure(0, weight=1)
        ttk.Label(footer, textvariable=self.status, style="Subtle.TLabel", wraplength=480).grid(
            row=0, column=0, sticky="w"
        )
        self.timer = ttk.Label(footer, style="Subtle.TLabel")
        self.timer.grid(row=0,column=1,sticky="e",padx=(4,8))
        self.progress = ttk.Progressbar(footer, mode="indeterminate", length=84)
        self.progress.grid(row=0, column=2, sticky="e")
        self.stop_button = ttk.Button(footer, text="Stop", style="Stop.TButton", command=self.stop)
        self.stop_button.grid(row=0,column=3,sticky="e",padx=(12,0))
        for control in (self.progress, self.timer, self.stop_button):
            control.grid_remove()

    def _update_controls(self):
        self.open_button.configure(state="disabled" if self.busy else "normal")
        self.export.configure(state="normal" if self.pages and not self.busy else "disabled")
        for control in (self.vector, self.editable, self.facsimile):
            control.configure(state="disabled" if self.busy else "normal")
        self.previous.configure(state="normal" if self.index > 0 else "disabled")
        self.next.configure(state="normal" if self.index + 1 < len(self.pages) else "disabled")
        self.open_pdf.configure(state="normal" if self.latest_pdf else "disabled")
        self.open_output.configure(state="normal" if self.latest_output else "disabled")
        self.page_label.set(f"Page {self.index + 1} of {len(self.pages)}" if self.pages else "No pages")

    def _queue_preview(self, _event):
        if self.resizing is not None:
            self.root.after_cancel(self.resizing)
        self.resizing = self.root.after(75, self._draw_preview)

    def _draw_preview(self):
        self.resizing = None
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if min(width, height) < 70:
            return
        self.canvas.delete("all")
        self.image = None
        if not self.pages:
            self.canvas.create_text(width / 2, height / 2, text="Open an .rnote sheet to see its pages",
                                    fill=SECONDARY, font=("Segoe UI", 12), width=width - 30)
            return
        with Image.open(self.pages[self.index]) as page:
            page.thumbnail((width - 36, height - 36), Image.Resampling.LANCZOS)
            self.image = ImageTk.PhotoImage(page, master=self.root)
        self.canvas.create_image(width / 2, height / 2, image=self.image)

    def show_page(self, delta):
        if 0 <= self.index + delta < len(self.pages):
            self.index += delta
            self._update_controls()
            self._queue_preview(None)

    def pick_source(self):
        if self.busy:
            return
        desktop = Path.home() / "Desktop"
        initial = self.source.parent if self.source else (desktop if desktop.is_dir() else Path.home())
        selected = filedialog.askopenfilename(parent=self.root, title="Open an Rnote sheet",
                                              initialdir=initial,
                                              filetypes=[("Rnote sheets", "*.rnote")])
        if selected:
            self.load_source(Path(selected))

    def load_source(self, source):
        ink = {}
        def render(report):
            archive = tempfile.TemporaryDirectory(prefix="rnote-to-latex-")
            try:
                # Pick up renderer fixes even when this window predates the update.
                renderer = importlib.reload(rnote_renderer)
                pages = renderer.render_rnote(source, Path(archive.name), report=report, ink=ink)
                if not pages:
                    raise ValueError("The sheet has no pages to export.")
            except Exception:
                archive.cleanup()
                raise
            return archive, pages

        def loaded(result):
            archive, pages = result
            if self.archive:
                self.archive.cleanup()
            self.archive = archive
            if source != self.source:
                self.latest_output = None
                self.latest_pdf = None
            self.source = source
            self.pages = pages
            self.ink = ink
            self.transcriptions.clear()
            self.tikz_pages.clear()
            self.index = 0
            self.root.title(f"{WINDOW_TITLE} — {source.name}")
            self.filename.set(source.name)
            orientation = "Landscape" if backend.is_landscape(pages[0]) else "Portrait"
            self.status.set(f"{len(pages)} {'page' if len(pages) == 1 else 'pages'} ready to export  ·  {orientation}")
            self._queue_preview(None)

        self._start("Rendering the Rnote sheet…", render, loaded)

    def pick_destination(self):
        if not self.pages or self.busy:
            return
        importlib.reload(backend)
        codex_path = None
        vector = self.mode.get() == "tikz"
        if vector or self.mode.get() == "editable":
            completed = self.tikz_pages if vector else self.transcriptions
            pending = len(self.pages) - len(completed)
            codex_path = backend.find_codex() if pending else ""
            if pending and not codex_path:
                messagebox.showerror("Codex CLI unavailable",
                                     "Install the Codex CLI or add it to PATH to use editable export.", parent=self.root)
                return
        suffix = "_TikZ" if vector else "_LaTeX"
        selected = filedialog.asksaveasfilename(parent=self.root, title="Choose where to save the .tex and .pdf",
                                                initialdir=self.source.parent,
                                                initialfile=self.source.stem + suffix + ".tex",
                                                defaultextension=".tex", filetypes=[("LaTeX source", "*.tex")])
        if not selected:
            return
        path = Path(selected)
        if path.suffix.casefold() != ".tex":
            messagebox.showerror("Choose a .tex filename", "Name the output file with a .tex extension.", parent=self.root)
            return
        pdf_path = path.with_suffix(".pdf")
        if pdf_path.exists() and not messagebox.askokcancel(
            "Replace existing PDF?", f"{pdf_path.name} already exists in this folder. Replace it?",
            parent=self.root, default=messagebox.CANCEL,
        ):
            return
        if codex_path:
            if not messagebox.askokcancel(
                "Transcribe with Codex?",
                f"Send {pending} rendered {'page' if pending == 1 else 'pages'} to OpenAI with your Codex sign-in? "
                "The app checks typos and scientific errors without adding notes. For a continuing "
                "exercise, up to two previous transcriptions provide context. Please verify the results.\n\n"
                "The .tex includes any images. Only the .tex and PDF are saved.\n\n"
                "Failed pages are retried once, then kept as images. Use Stop to pause. "
                "Closing the window ends the session.",
                parent=self.root, default=messagebox.CANCEL,
            ):
                return
        self.export_document(path, codex_path, vector=vector)

    def export_document(self, path, codex_path, *, vector=False):
        images = tuple(self.pages)
        issues = {}
        stats = {}

        def convert(report):
            if vector:
                transcriptions, page_issues = tikz.transcribe_document(
                    codex_path, images, self.tikz_pages, report, ink=self.ink
                )
                issues.update(page_issues)
                stats["crops"] = [str(n) for n, p in enumerate(transcriptions, 1) if p and p.needs_images()]
                stats["ink"] = [str(n) for n, p in enumerate(transcriptions, 1) if p and any(p.traces)]
                stats["tikz"] = sum(sum(map(bool, p.drawings)) for p in transcriptions if p)
            elif codex_path is not None:
                transcriptions, page_issues = backend.transcribe_document(
                    codex_path, images, self.transcriptions, report
                )
                issues.update(page_issues)
            job.checkpoint()
            report("Fitting solutions with their exercises and compiling the PDF…"
                   if codex_path is not None else "Saving LaTeX and compiling the PDF…")
            try:
                if vector:
                    pdf = tikz.save_pdf(path, images, transcriptions)
                elif codex_path is None:
                    pdf = backend.save_facsimile_pdf(path, images)
                else:
                    pdf = backend.save_transcription_pdf(path, images, transcriptions)
            except backend.PdfCompilationError as error:
                return None, str(error)
            return pdf, None

        def saved(result):
            self.latest_pdf, compilation_error = result
            self.latest_output = path
            notice = ""
            if issues:
                page_numbers = ", ".join(map(str, issues))
                notice = (f"Original images retained for Rnote pages {page_numbers}.\n"
                          f"Rnote page {next(iter(issues))} — {next(iter(issues.values()))}\n\n"
                          "Export again to retry those pages. Completed transcriptions are kept "
                          "while the sheet stays open.")
            if vector and stats["crops"]:
                notice += "\n\nOriginal details kept as image crops from Rnote pages " + ", ".join(stats["crops"]) + "."
            if compilation_error:
                self.status.set(f"Saved {path.name}. PDF compilation failed.")
                messagebox.showwarning("LaTeX saved", (compilation_error + "\n\n" + notice).strip(), parent=self.root)
                return
            if issues:
                self.status.set(f"Saved both files. {len(issues)} of {len(images)} pages kept as images.")
            elif vector:
                extra = "  ·  Ink from Rnote page(s) " + ", ".join(stats["ink"]) if stats["ink"] else ""
                self.status.set(f"Saved .tex + PDF  ·  {stats['tikz']} TikZ diagrams" + extra)
            else:
                self.status.set(f"Saved {path.name} and {self.latest_pdf.name}.")
            if notice:
                messagebox.showwarning("Saved with items to check", notice.strip(), parent=self.root)

        self._start("Exporting the document…", convert, saved)

    def _start(self, label, work, on_success):
        if self.busy or self.closing:
            return
        self.busy = True
        self.started_at = time.monotonic()
        self.clock_value = ""
        stop = self.stop_event = threading.Event()
        self.status.set(label)
        self._update_controls()
        self.timer.configure(text="00:00")
        self.stop_button.configure(state="normal", text="Stop")
        for control in (self.progress, self.timer, self.stop_button):
            control.grid()
        self.progress.start(18)

        def worker():
            try:
                with job.cancellable(stop):
                    value = work(lambda status: self.tasks.put(("status", status)))
            except job.Cancelled:
                self.tasks.put(("cancelled", None))
            except Exception as error:
                self.tasks.put(("cancelled" if stop.is_set() else "error", str(error) or type(error).__name__))
            else:
                self.tasks.put(("done", (on_success, value)))

        threading.Thread(target=worker, daemon=True).start()

    def _poll_tasks(self):
        self.poll_id = None
        if self.busy:
            elapsed = int(time.monotonic() - self.started_at)
            stamp = f"{elapsed // 60:02d}:{elapsed % 60:02d}"
            if stamp != self.clock_value:
                self.timer.configure(text=stamp)
                self.clock_value = stamp
        try:
            while True:
                event, value = self.tasks.get_nowait()
                if event == "status":
                    if not self.stop_event.is_set():
                        self.status.set(value)
                    continue
                self.progress.stop()
                for control in (self.progress, self.timer, self.stop_button):
                    control.grid_remove()
                self.busy = False
                if self.closing:
                    self._destroy()
                    return
                if event == "cancelled":
                    self.status.set("Stopped. Export again to resume with completed pages while this sheet is open.")
                elif event == "done":
                    on_success, result = value
                    on_success(result)
                else:
                    self.status.set("The operation could not be completed.")
                    messagebox.showerror(WINDOW_TITLE, value, parent=self.root)
                self._update_controls()
        except queue.Empty:
            pass
        if not self.closing or self.busy:
            self.poll_id = self.root.after(70, self._poll_tasks)

    def open_output_folder(self):
        if self.latest_output:
            try:
                os.startfile(str(self.latest_output.parent))
            except OSError as error:
                messagebox.showerror("Unable to open the output folder", str(error), parent=self.root)

    def open_output_pdf(self):
        if self.latest_pdf:
            try:
                os.startfile(str(self.latest_pdf))
            except OSError as error:
                messagebox.showerror("Unable to open the PDF", str(error), parent=self.root)

    def stop(self):
        if not self.busy or self.stop_event.is_set():
            return
        self.stop_event.set()
        self.stop_button.configure(state="disabled", text="Stopping…")
        self.status.set("Stopping the current operation…")

    def close(self):
        if self.closing:
            return
        self.closing = True
        if self.busy:
            self.root.withdraw()
            self.stop()
            return
        self._destroy()

    def _destroy(self):
        for timer in (self.poll_id, self.resizing):
            if timer is not None:
                self.root.after_cancel(timer)
        try:
            if self.archive:
                self.archive.cleanup()
        finally:
            self.root.destroy()


def main():
    root = tk.Tk()
    app = App(root)
    files = [argument for argument in sys.argv[1:] if argument and argument != "--choose"]
    if files:
        root.after(100, app.load_source, Path(files[0]))
    else:
        root.after(100, app.pick_source)
    root.mainloop()


if __name__ == "__main__":
    main()
