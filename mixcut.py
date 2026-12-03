"""MixCut Audio desktop application."""

import os
import tkinter as tk
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from tkinter import filedialog, messagebox, ttk

from tkinterdnd2 import DND_FILES, TkinterDnD

from batch import Job, run_batch


VERSION = "1.1.0"
BG = "#11161B"
PANEL = "#192128"
FIELD = "#12191F"
BORDER = "#36444F"
INPUT_BORDER = "#5A6F7D"
TEXT = "#EEF3F5"
MUTED = "#ABBCC5"
ACCENT = "#75E2CD"
ACCENT_HOVER = "#9DECD9"
INK = "#132A29"
ERROR = "#FFAAAE"
SAFE_BG = "#172B2C"
FONT = "Segoe UI"
STATES = {
    "waiting": ("Đang chờ", MUTED),
    "running": ("Đang xử lý", ACCENT),
    "success": ("Thành công", ACCENT),
    "error": ("Lỗi", ERROR),
}


def frame(parent, bg=PANEL, outlined=False):
    return tk.Frame(parent, bg=bg, highlightthickness=int(outlined), highlightbackground=BORDER)


def label(parent, text="", *, size=10, bold=False, fg=TEXT, anchor="w", **kwargs):
    return tk.Label(
        parent, text=text, font=(FONT, size, "bold" if bold else "normal"),
        bg=parent.cget("bg"), fg=fg, anchor=anchor, **kwargs,
    )


def button(parent, text, command, *, primary=False):
    bg, fg = (ACCENT, INK) if primary else (PANEL, TEXT)
    return tk.Button(
        parent, text=text, command=command, font=(FONT, 10, "bold"),
        bg=bg, fg=fg, activebackground=ACCENT_HOVER if primary else BORDER,
        activeforeground=fg, disabledforeground="#83929A", relief="flat",
        overrelief="flat", bd=0, padx=12, pady=8, cursor="hand2",
        highlightthickness=1, highlightbackground=ACCENT if primary else INPUT_BORDER,
        highlightcolor=ACCENT, takefocus=True,
    )


def register_drop(widget, handler):
    """Register `widget` and every descendant as a file-drop target.

    A native OS drop only fires on the exact child window under the cursor, so a
    plain Frame isn't enough — children stacked on top of it must each register too
    for the whole visual area (a card, a panel) to feel droppable anywhere on it.
    """
    try:
        widget.drop_target_register(DND_FILES)
        widget.dnd_bind("<<Drop>>", handler)
    except tk.TclError:
        pass
    for child in widget.winfo_children():
        register_drop(child, handler)


def entry(parent, variable, width=12):
    return tk.Entry(
        parent, textvariable=variable, width=width, font=(FONT, 11),
        bg=FIELD, fg=TEXT, disabledbackground=FIELD, disabledforeground=MUTED,
        insertbackground=TEXT, selectbackground=ACCENT, selectforeground=INK,
        relief="flat", highlightthickness=1, highlightbackground=INPUT_BORDER,
        highlightcolor=ACCENT,
    )


class JobCard:
    def __init__(self, app):
        self.app = app
        self.view = frame(app.cards, outlined=True)
        self.view.pack(fill="x", pady=(0, 12))
        self.folder = tk.StringVar(self.view)
        self.filename = tk.StringVar(self.view)
        self.segments = []
        self.output = None

        header = frame(self.view)
        header.pack(fill="x", padx=16, pady=(12, 10))
        self.title = label(header, size=13, bold=True)
        self.title.pack(side="left")
        self.remove_button = button(header, "Xoá file", lambda: app.remove_job(self))
        self.remove_button.pack(side="right")
        self.status = label(header, "Đang chờ", fg=MUTED)
        self.status.pack(side="right", padx=(12, 12))

        fields = frame(self.view)
        fields.pack(fill="x", padx=16)
        fields.columnconfigure(0, weight=1)
        fields.columnconfigure(1, weight=1)
        label(fields, "Thư mục chứa MP3").grid(row=0, column=0, sticky="w")
        label(fields, "Tên file (.mp3)").grid(row=0, column=1, sticky="w", padx=(12, 0))
        folder_picker = frame(fields)
        folder_picker.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        self.folder_entry = entry(folder_picker, self.folder)
        self.folder_entry.pack(side="left", fill="both", expand=True)
        self.pick_button = button(folder_picker, "Chọn…", self.choose_folder)
        self.pick_button.pack(side="left", padx=(6, 0))
        self.name_entry = entry(fields, self.filename, width=10)
        self.name_entry.grid(row=1, column=1, sticky="nsew", padx=(12, 0), pady=(4, 0))

        tk.Frame(self.view, bg=BORDER, height=1).pack(fill="x", padx=16, pady=12)
        segments_header = frame(self.view)
        segments_header.pack(fill="x", padx=16)
        segment_labels = frame(segments_header)
        segment_labels.pack(side="left")
        label(segment_labels, "Đoạn cần cắt bỏ", bold=True).pack(anchor="w")
        label(segment_labels, "H:MM:SS, MM:SS hoặc số giây", fg=MUTED).pack(anchor="w")
        self.add_button = button(segments_header, "+ Đoạn cắt", self.add_segment)
        self.add_button.pack(side="right")
        self.range_list = frame(self.view)
        self.range_list.pack(fill="x", padx=16, pady=(4, 0))

        self.result = frame(self.view)
        self.result.columnconfigure(0, weight=1)
        self.detail = label(self.result, fg=MUTED, justify="left")
        self.detail.grid(row=0, column=0, sticky="ew")
        self.open_button = button(self.result, "Mở thư mục chứa file", self.open_output)
        self.view.bind("<Configure>", self.resize_detail)
        self.result_space = frame(self.view)
        self.result_space.pack(fill="x", pady=(0, 4))
        self.controls = [self.remove_button, self.folder_entry, self.pick_button,
                         self.name_entry, self.add_button]
        for control in self.controls:
            app.reveal_focus(control)

        self.add_segment(focus=False)
        self.filename.trace_add("write", self.mark_edited)
        self.folder.trace_add("write", self.mark_edited)
        register_drop(self.view, self.on_drop)

    def on_drop(self, event):
        self.app.import_dropped_files(self.app.tk.splitlist(event.data), target_job=self)

    def resize_detail(self, event):
        self.update_detail_width(event.width)

    def update_detail_width(self, width):
        button_width = self.open_button.winfo_reqwidth() + 10 if self.output else 0
        self.detail.configure(wraplength=max(100, width - 38 - button_width))

    def choose_folder(self):
        selected = filedialog.askdirectory(
            parent=self.app, initialdir=self.folder.get() or None, mustexist=True,
            title="Chọn thư mục chứa MP3",
        )
        if selected:
            self.folder.set(selected)
            self.name_entry.focus_set()

    def add_segment(self, focus=True):
        row = frame(self.range_list)
        row.pack(fill="x", pady=(0, 8))
        row.columnconfigure(1, weight=1)
        row.columnconfigure(3, weight=1)
        label(row, "Bắt đầu", fg=MUTED).grid(row=0, column=1, sticky="w", pady=(0, 4))
        label(row, "Kết thúc", fg=MUTED).grid(row=0, column=3, sticky="w", pady=(0, 4))
        start = tk.StringVar(row)
        end = tk.StringVar(row)
        number = label(row, str(len(self.segments) + 1), fg=MUTED, width=3)
        number.grid(row=1, column=0, sticky="w")
        start_entry = entry(row, start)
        start_entry.grid(row=1, column=1, sticky="nsew")
        label(row, "→", fg=MUTED, width=4, justify="center", anchor="center").grid(row=1, column=2)
        end_entry = entry(row, end)
        end_entry.grid(row=1, column=3, sticky="nsew")
        remove = button(row, "Xoá", lambda: self.remove_segment(row))
        remove.grid(row=1, column=4, sticky="e", padx=(8, 0))
        self.segments.append((row, number, start, end, (start_entry, end_entry, remove)))
        for control in (start_entry, end_entry, remove):
            self.app.reveal_focus(control)
        start.trace_add("write", self.mark_edited)
        end.trace_add("write", self.mark_edited)
        if focus:
            self.mark_edited()
            start_entry.focus_set()

    def remove_segment(self, row):
        self.segments = [segment for segment in self.segments if segment[0] is not row]
        row.destroy()
        for index, (_, number, *_rest) in enumerate(self.segments, 1):
            number.configure(text=str(index))
        self.mark_edited()
        self.add_button.focus_set()

    def snapshot(self):
        return Job(self.folder.get(), self.filename.get(), tuple(
            (start.get(), end.get()) for _, _, start, end, _ in self.segments
        ))

    def enable_editing(self, enabled):
        state = "normal" if enabled else "disabled"
        for control in self.controls:
            control.configure(state=state)
        for _, _, _, _, controls in self.segments:
            for control in controls:
                control.configure(state=state)

    def mark_edited(self, *_args):
        self.set_status("waiting")

    def set_status(self, state, message="", output=None):
        title, color = STATES[state]
        self.status.configure(text=title, fg=color)
        self.output = output
        self.open_button.grid_remove()
        if output:
            self.open_button.grid(row=0, column=1, sticky="e", padx=(10, 0))
        if output or message:
            self.detail.configure(text=str(output) if output else message, fg=color)
            self.result.pack(fill="x", padx=16, pady=(2, 0), before=self.result_space)
            self.update_detail_width(self.view.winfo_width())
        else:
            self.result.pack_forget()

    def open_output(self):
        if self.output:
            try:
                os.startfile(self.output.parent)
            except OSError as error:
                messagebox.showerror("Không mở được thư mục xuất", str(error), parent=self.app)


class MixCutApp(TkinterDnD.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"MixCut Audio {VERSION}")
        self.configure(bg=BG)
        width = min(1140, self.winfo_screenwidth() - 60)
        height = min(760, self.winfo_screenheight() - 100)
        self.geometry(f"{width}x{height}")
        self.minsize(820, 540)
        self.jobs = []
        self.events = Queue()
        self.running = False
        self.succeeded = 0
        self.failed = 0
        self.protocol("WM_DELETE_WINDOW", self.close)

        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Mix.Horizontal.TProgressbar", thickness=6, background=ACCENT,
                        troughcolor=BORDER, borderwidth=0, lightcolor=ACCENT, darkcolor=ACCENT)
        style.configure("Mix.Vertical.TScrollbar", background=BORDER, troughcolor=BG,
                        bordercolor=BG, arrowcolor=TEXT, width=12)
        style.map("Mix.Vertical.TScrollbar", background=[("active", INPUT_BORDER)])

        masthead = frame(self, BG)
        masthead.pack(fill="x", padx=24, pady=(20, 16))
        mark = tk.Canvas(masthead, width=46, height=46, bg=SAFE_BG, highlightthickness=0, takefocus=False)
        mark.pack(side="left", padx=(0, 12))
        for x, h in zip((10, 16, 22, 28, 34), (10, 18, 27, 16, 8)):
            mark.create_line(x + 1, 23 - h / 2, x + 1, 23 + h / 2, fill=ACCENT, width=3,
                             capstyle="round")
        heading = frame(masthead, BG)
        heading.pack(side="left")
        title_row = frame(heading, BG)
        title_row.pack(anchor="w")
        label(title_row, "MixCut Audio", size=20, bold=True).pack(side="left")
        label(title_row, f"v{VERSION}", size=10, fg=MUTED).pack(side="left", padx=(8, 0), pady=(7, 0))
        label(heading, "Cắt bỏ nhiều đoạn và nối phần còn lại thành MP3.", fg=MUTED).pack(anchor="w")
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x")

        body = frame(self, BG)
        body.pack(fill="both", expand=True, padx=24, pady=16)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)

        left = frame(body, BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        left_head = frame(left, BG)
        left_head.pack(fill="x", pady=(0, 10))
        label(left_head, "Danh sách file", size=14, bold=True).pack(side="left")
        self.count_label = label(left_head, fg=MUTED)
        self.count_label.pack(side="left", padx=12)
        self.add_file_button = button(left_head, "+ Thêm file", self.add_job)
        self.add_file_button.pack(side="right")
        label(left, "hoặc kéo-thả file MP3 vào danh sách bên dưới", fg=MUTED).pack(anchor="w", pady=(0, 8))

        list_view = frame(left, BG)
        list_view.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(list_view, width=1, height=1, background=BG,
                                highlightthickness=0, takefocus=False, yscrollincrement=24)
        scroll = ttk.Scrollbar(list_view, style="Mix.Vertical.TScrollbar",
                               command=self.canvas.yview, takefocus=False)
        scroll.pack(side="right", fill="y", padx=(6, 0))
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.configure(yscrollcommand=scroll.set)
        self.cards = frame(self.canvas, BG)
        self.cards_window = self.canvas.create_window(0, 0, window=self.cards, anchor="nw")
        self.cards.bind("<Configure>", self.sync_scroll_region)
        self.canvas.bind("<Configure>", self.fit_cards)
        self.bind_all("<MouseWheel>", self.scroll_cards, add="+")
        self.empty = label(self.cards, "Chọn + Thêm file hoặc kéo-thả MP3 vào đây để bắt đầu.",
                           size=12, fg=MUTED)
        register_drop(self.canvas, self.on_drop_list)
        register_drop(self.cards, self.on_drop_list)

        right = frame(body, BG)
        right.grid(row=0, column=1, sticky="ns")
        safe = frame(right, SAFE_BG, outlined=True)
        safe.pack(fill="x", pady=(0, 12))
        label(safe, "Ghi đè file gốc", size=12, bold=True, fg=ACCENT).pack(anchor="w", padx=14, pady=(12, 2))
        label(safe, "Cắt xong sẽ GHI ĐÈ thẳng lên đúng\nfile MP3 gốc, không tạo bản sao.",
              fg=TEXT, justify="left").pack(anchor="w", padx=14, pady=(0, 12))
        log_panel = frame(right, outlined=True)
        log_panel.pack(fill="both", expand=True)
        label(log_panel, "Kết quả xử lý", size=13, bold=True).pack(anchor="w", padx=14, pady=(12, 2))
        self.log_summary = label(log_panel, "Chưa có kết quả", fg=MUTED)
        self.log_summary.pack(anchor="w", padx=14, pady=(0, 8))
        log_view = frame(log_panel)
        log_view.pack(fill="both", expand=True, padx=8, pady=(0, 10))
        self.log = tk.Text(log_view, width=30, height=7, font=(FONT, 10), bg=FIELD, fg=TEXT,
                           wrap="word", state="disabled", borderwidth=0, padx=8, pady=8,
                           highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT)
        log_scroll = ttk.Scrollbar(log_view, style="Mix.Vertical.TScrollbar",
                                   command=self.log.yview, takefocus=False)
        log_scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        self.log.configure(yscrollcommand=log_scroll.set)
        self.log.tag_configure("success", foreground=ACCENT, font=(FONT, 10, "bold"))
        self.log.tag_configure("error", foreground=ERROR, font=(FONT, 10, "bold"))

        tk.Frame(self, bg=BORDER, height=1).pack(fill="x")
        footer = frame(self)
        footer.pack(fill="x")
        self.run_button = button(footer, "Chạy tất cả", self.start_batch, primary=True)
        self.run_button.pack(side="right", padx=24, pady=12)
        progress_box = frame(footer)
        progress_box.pack(side="left", fill="x", expand=True, padx=(24, 0), pady=10)
        self.progress_label = label(progress_box, "Danh sách chưa chạy", fg=MUTED)
        self.progress_label.pack(anchor="w", pady=(0, 5))
        self.progress = ttk.Progressbar(progress_box, style="Mix.Horizontal.TProgressbar")
        self.progress.pack(fill="x")

        self.add_job(focus=False)

    def sync_scroll_region(self, _event):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def fit_cards(self, event):
        self.canvas.itemconfigure(self.cards_window, width=event.width)

    def scroll_cards(self, event):
        widget = event.widget
        while widget is not None:
            if widget in (self.canvas, self.cards):
                steps = max(1, abs(event.delta) // 120) if event.delta else 0
                self.canvas.yview_scroll(-steps if event.delta > 0 else steps, "units")
                return "break"
            widget = widget.master
        return None

    def reveal_focus(self, widget):
        widget.bind("<FocusIn>", lambda _: self.after_idle(self.show_widget, widget), add="+")

    def show_widget(self, widget):
        if not widget.winfo_exists():
            return
        height = self.cards.winfo_height()
        visible = self.canvas.winfo_height()
        if height <= visible:
            return
        top = widget.winfo_rooty() - self.cards.winfo_rooty()
        bottom = top + widget.winfo_height()
        offset = self.canvas.canvasy(0)
        if top < offset:
            self.canvas.yview_moveto(max(0, top - 24) / height)
        elif bottom > offset + visible:
            self.canvas.yview_moveto((bottom - visible + 24) / height)

    def add_job(self, focus=True):
        job = JobCard(self)
        self.jobs.append(job)
        self.refresh_jobs()
        if focus:
            job.folder_entry.focus_set()
            self.after_idle(self.show_widget, job.folder_entry)
        return job

    def remove_job(self, job):
        self.jobs.remove(job)
        job.view.destroy()
        self.refresh_jobs()
        self.add_file_button.focus_set()

    def on_drop_list(self, event):
        self.import_dropped_files(self.tk.splitlist(event.data))

    def import_dropped_files(self, paths, target_job=None):
        files = [Path(p) for p in paths if Path(p).is_file() and Path(p).suffix.lower() == ".mp3"]
        if not files:
            messagebox.showwarning("Không phải MP3", "Chỉ hỗ trợ kéo-thả file .mp3 vào đây.", parent=self)
            return
        remaining = files
        if target_job is not None:
            self._fill_job(target_job, remaining[0])
            remaining = remaining[1:]
        elif len(self.jobs) == 1 and not self.jobs[0].folder.get().strip() \
                and not self.jobs[0].filename.get().strip():
            self._fill_job(self.jobs[0], remaining[0])
            remaining = remaining[1:]
        for path in remaining:
            self._fill_job(self.add_job(focus=False), path)
        last = target_job or self.jobs[-1]
        self.after_idle(self.show_widget, last.folder_entry)

    def _fill_job(self, job, path):
        job.folder.set(str(path.parent))
        job.filename.set(path.name)

    def refresh_jobs(self):
        for index, job in enumerate(self.jobs, 1):
            job.title.configure(text=f"File {index}")
        self.count_label.configure(text=f"{len(self.jobs)} file")
        self.run_button.configure(state="normal" if self.jobs else "disabled")
        if self.jobs:
            self.empty.pack_forget()
        else:
            self.empty.pack(anchor="w", padx=12, pady=18)

    def start_batch(self):
        if self.running or not self.jobs:
            return
        self.running = True
        self.succeeded = self.failed = 0
        snapshot = tuple(job.snapshot() for job in self.jobs)
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.add_file_button.configure(state="disabled")
        self.run_button.configure(state="disabled", text="Đang xử lý…")
        self.log_summary.configure(text="Đang xử lý")
        self.progress.configure(maximum=len(snapshot), value=0)
        for job in self.jobs:
            job.set_status("waiting")
            job.enable_editing(False)
        Thread(target=run_batch, args=(snapshot, self.events.put), daemon=True).start()
        self.after(80, self.poll_batch)

    def poll_batch(self):
        while True:
            try:
                event = self.events.get_nowait()
            except Empty:
                break
            if event.state == "done":
                self.finish_batch()
                return
            job = self.jobs[event.index]
            job.set_status(event.state, event.message, event.output)
            if event.state == "running":
                self.progress_label.configure(text=f"Đang xử lý file {event.index + 1}/{len(self.jobs)}")
                continue
            self.succeeded += int(event.state == "success")
            self.failed += int(event.state == "error")
            self.progress.configure(value=self.succeeded + self.failed)
            self.log_summary.configure(text=f"{self.succeeded} thành công  ·  {self.failed} lỗi")
            self.write_result(event, job)
        self.after(80, self.poll_batch)

    def write_result(self, event, job):
        name = job.filename.get().strip()
        subject = f"File {event.index + 1}" + (f" · {name}" if name else "")
        status = STATES[event.state][0]
        self.log.configure(state="normal")
        self.log.insert("end", f"{subject}\n")
        self.log.insert("end", f"{status}\n", event.state)
        self.log.insert("end", f"{event.output or event.message}\n\n")
        self.log.configure(state="disabled")
        self.log.see("end")

    def finish_batch(self):
        self.running = False
        self.progress_label.configure(text=f"Đã xử lý {len(self.jobs)}/{len(self.jobs)} file")
        for job in self.jobs:
            job.enable_editing(True)
        self.add_file_button.configure(state="normal")
        self.run_button.configure(state="normal", text="Chạy tất cả")

    def close(self):
        if self.running:
            messagebox.showinfo("Đang xử lý", "Đợi xử lý xong danh sách rồi đóng MixCut Audio.", parent=self)
        else:
            self.destroy()


if __name__ == "__main__":
    MixCutApp().mainloop()
