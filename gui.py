#!/usr/bin/env python3
"""
AutoReels GUI
Запуск: py -3.11 gui.py
"""

import os
import sys
import threading
import subprocess
import tkinter as tk
from tkinter import ttk, filedialog, scrolledtext

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "capcut_subtitles.py")

BG         = "#0f0f0f"
SURFACE    = "#1a1a1a"
SURFACE2   = "#2a2a2a"
ACCENT     = "#f5c518"
ACCENT_DIM = "#c9a114"
TEXT       = "#ffffff"
TEXT_DIM   = "#666666"
SUCCESS    = "#4caf50"
ERROR      = "#f44336"
PROCESSING = "#2196f3"


class PlaceholderEntry(tk.Entry):
    def __init__(self, master, placeholder="", **kwargs):
        super().__init__(master, **kwargs)
        self.placeholder = placeholder
        self._active = False
        if placeholder:
            self.insert(0, placeholder)
            self.configure(fg=TEXT_DIM)
        self.bind("<FocusIn>",  self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<<Paste>>",  self._on_paste)

    def _on_focus_in(self, event=None):
        if not self._active and self.get() == self.placeholder:
            self.delete(0, "end"); self.configure(fg=TEXT); self._active = True

    def _on_focus_out(self, event=None):
        if not self.get():
            self.insert(0, self.placeholder); self.configure(fg=TEXT_DIM); self._active = False

    def _on_paste(self, event=None):
        if not self._active:
            self.delete(0, "end"); self.configure(fg=TEXT); self._active = True

    def get_value(self):
        val = self.get().strip()
        return None if (not val or val == self.placeholder) else val

    def set_value(self, val):
        self.delete(0, "end"); self.insert(0, val)
        self.configure(fg=TEXT); self._active = True


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("AutoReels")
        self.geometry("740x720")
        self.minsize(640, 600)
        self.configure(bg=BG)
        self._process   = None
        self._running   = False
        self._queue     = []   # список url/path
        self._statuses  = []   # "pending" | "processing" | "done" | "error"
        self._queue_idx = 0
        self._lock      = threading.Lock()
        self._build_ui()

    def _build_ui(self):
        # Заголовок
        hdr = tk.Frame(self, bg=BG)
        hdr.pack(fill="x", padx=20, pady=(16, 8))
        tk.Label(hdr, text="AUTO", font=("Segoe UI", 20, "bold"), fg=ACCENT, bg=BG).pack(side="left")
        tk.Label(hdr, text="REELS", font=("Segoe UI", 20, "bold"), fg=TEXT, bg=BG).pack(side="left")
        tk.Label(hdr, text="  субтитры + нарезка для TikTok",
                 font=("Segoe UI", 9), fg=TEXT_DIM, bg=BG).pack(side="left", pady=3)
        tk.Frame(self, bg=SURFACE2, height=1).pack(fill="x", padx=20)

        body = tk.Frame(self, bg=BG, padx=20, pady=12)
        body.pack(fill="both", expand=True)

        # ── Добавление в очередь ──
        self._label(body, "ДОБАВИТЬ В ОЧЕРЕДЬ")
        add_row = tk.Frame(body, bg=BG)
        add_row.pack(fill="x", pady=(4, 4))

        self.source_var = tk.StringVar(value="url")
        for val, txt in [("url", "YouTube URL"), ("file", "Файл")]:
            tk.Radiobutton(add_row, text=txt, variable=self.source_var, value=val,
                           command=self._on_source_change,
                           bg=BG, fg=TEXT_DIM, selectcolor=BG,
                           activebackground=BG, activeforeground=TEXT,
                           font=("Segoe UI", 9), bd=0).pack(side="left", padx=(0, 8))

        self.add_entry = PlaceholderEntry(
            add_row, placeholder="https://youtube.com/watch?v=...",
            bg=SURFACE, fg=TEXT_DIM, font=("Segoe UI", 10), bd=0, relief="flat",
            insertbackground=TEXT, highlightthickness=1,
            highlightbackground=SURFACE2, highlightcolor=ACCENT)
        self.add_entry.pack(side="left", fill="x", expand=True, ipady=6)

        self.browse_btn = self._small_btn(add_row, " Обзор ", self._browse)
        self.browse_btn.pack_forget()
        self._small_btn(add_row, " + Добавить ", self._add_to_queue).pack(side="left", padx=(6, 0))
        self.add_entry.bind("<Return>", lambda e: self._add_to_queue())

        # ── Список очереди ──
        self._label(body, "ОЧЕРЕДЬ")

        list_frame = tk.Frame(body, bg=SURFACE, highlightthickness=1, highlightbackground=SURFACE2)
        list_frame.pack(fill="both", expand=True, pady=(4, 4))

        self.queue_listbox = tk.Listbox(
            list_frame, bg=SURFACE, fg=TEXT, font=("Consolas", 9),
            bd=0, relief="flat", selectbackground="#333",
            selectforeground=ACCENT, activestyle="none",
            height=7, highlightthickness=0)
        self.queue_listbox.pack(side="left", fill="both", expand=True, padx=6, pady=6)

        sb = tk.Scrollbar(list_frame, orient="vertical", command=self.queue_listbox.yview)
        sb.pack(side="right", fill="y")
        self.queue_listbox.configure(yscrollcommand=sb.set)

        # Кнопки управления очередью
        q_btns = tk.Frame(body, bg=BG)
        q_btns.pack(fill="x", pady=(2, 8))
        self._small_btn(q_btns, " Удалить выбранное ", self._remove_selected).pack(side="left")
        self._small_btn(q_btns, " Очистить всё ", self._clear_queue).pack(side="left", padx=(6, 0))
        self.count_lbl = tk.Label(q_btns, text="0 видео", font=("Segoe UI", 9), fg=TEXT_DIM, bg=BG)
        self.count_lbl.pack(side="right")

        # ── Настройки ──
        self._label(body, "НАСТРОЙКИ")
        cfg = tk.Frame(body, bg=BG)
        cfg.pack(fill="x", pady=(4, 8))

        self.lang_var     = tk.StringVar(value="ru")
        self.model_var    = tk.StringVar(value="medium")
        self.chunk_var    = tk.StringVar(value="120")
        self.fontsize_var = tk.StringVar(value="50")
        self._style_cb()

        for label, var, values, w in [
            ("Язык", self.lang_var, ["ru","en","de","fr","es","auto"], 7),
            ("Модель Whisper", self.model_var, ["tiny","base","small","medium","large"], 10),
        ]:
            col = tk.Frame(cfg, bg=BG)
            col.pack(side="left", padx=(0, 20))
            tk.Label(col, text=label, font=("Segoe UI", 9, "bold"), fg=TEXT_DIM, bg=BG).pack(anchor="w")
            ttk.Combobox(col, textvariable=var, values=values, width=w, state="readonly").pack(anchor="w", pady=(4,0))

        for label, var, w in [
            ("Длина фрагмента (сек)", self.chunk_var, 7),
            ("Размер субтитров", self.fontsize_var, 5),
        ]:
            col = tk.Frame(cfg, bg=BG)
            col.pack(side="left", padx=(0, 20))
            tk.Label(col, text=label, font=("Segoe UI", 9, "bold"), fg=TEXT_DIM, bg=BG).pack(anchor="w")
            tk.Entry(col, textvariable=var, width=w, bg=SURFACE, fg=TEXT,
                     font=("Segoe UI", 10), bd=0, relief="flat", insertbackground=TEXT,
                     highlightthickness=1, highlightbackground=SURFACE2,
                     highlightcolor=ACCENT).pack(anchor="w", pady=(4,0), ipady=5)

        # Папка вывода
        self._label(body, "ПАПКА ВЫВОДА")
        out_row = tk.Frame(body, bg=BG)
        out_row.pack(fill="x", pady=(4, 10))
        self.out_entry = PlaceholderEntry(
            out_row, placeholder="output", bg=SURFACE, fg=TEXT_DIM,
            font=("Segoe UI", 10), bd=0, relief="flat", insertbackground=TEXT,
            highlightthickness=1, highlightbackground=SURFACE2, highlightcolor=ACCENT)
        self.out_entry.pack(side="left", fill="x", expand=True, ipady=7)
        self._small_btn(out_row, "  Обзор  ", self._browse_out).pack(side="left", padx=(6, 0))

        # Запуск
        self.run_btn = tk.Button(
            body, text="▶   ЗАПУСТИТЬ ОЧЕРЕДЬ", command=self._toggle,
            bg=ACCENT, fg="#000", activebackground=ACCENT_DIM, activeforeground="#000",
            font=("Segoe UI", 11, "bold"), bd=0, relief="flat", cursor="hand2", pady=12)
        self.run_btn.pack(fill="x", pady=(0, 6))

        self.progress_lbl = tk.Label(body, text="", font=("Segoe UI", 9), fg=TEXT_DIM, bg=BG)
        self.progress_lbl.pack(anchor="w")

        # Лог
        self._label(body, "ЛОГ")
        self.log = scrolledtext.ScrolledText(
            body, height=7, bg=SURFACE, fg=TEXT, font=("Consolas", 9),
            bd=0, relief="flat", insertbackground=TEXT, wrap="word", padx=10, pady=8)
        self.log.pack(fill="both", expand=True, pady=(4, 0))
        self.log.configure(state="disabled")
        self.log.tag_config("accent",  foreground=ACCENT)
        self.log.tag_config("success", foreground=SUCCESS)
        self.log.tag_config("error",   foreground=ERROR)
        self.log.tag_config("dim",     foreground=TEXT_DIM)
        self.log.tag_config("info",    foreground=PROCESSING)

    # ── Очередь ──────────────────────────────────────────────────────────────

    def _add_to_queue(self):
        val = self.add_entry.get_value()
        if not val:
            return
        with self._lock:
            self._queue.append(val)
            self._statuses.append("pending")
        short = val if len(val) <= 70 else "..." + val[-67:]
        self.queue_listbox.insert("end", f"  ○  {short}")
        self.queue_listbox.itemconfig("end", fg=TEXT_DIM)
        self._update_count()
        self.add_entry.delete(0, "end")
        self.add_entry._on_focus_out()

    def _remove_selected(self):
        sel = list(self.queue_listbox.curselection())
        if not sel:
            return
        with self._lock:
            # Не даём удалить уже обрабатываемый элемент
            if self._running:
                sel = [i for i in sel if i > self._queue_idx and self._statuses[i] == "pending"]
            for i in reversed(sel):
                self.queue_listbox.delete(i)
                self._queue.pop(i)
                self._statuses.pop(i)
        self._update_count()

    def _clear_queue(self):
        with self._lock:
            if self._running:
                # Удаляем только pending (не текущий и не завершённые)
                to_remove = [i for i in range(len(self._queue))
                             if i > self._queue_idx and self._statuses[i] == "pending"]
                for i in reversed(to_remove):
                    self.queue_listbox.delete(i)
                    self._queue.pop(i)
                    self._statuses.pop(i)
            else:
                self.queue_listbox.delete(0, "end")
                self._queue.clear()
                self._statuses.clear()
        self._update_count()

    def _update_count(self):
        n = len(self._queue)
        pending = sum(1 for s in self._statuses if s == "pending")
        if self._running:
            self.count_lbl.configure(text=f"{pending} ожидает / {n} всего", fg=ACCENT)
        else:
            self.count_lbl.configure(text=f"{n} видео", fg=ACCENT if n else TEXT_DIM)

    def _set_item_status(self, idx, status):
        """Обновить иконку и цвет элемента в listbox."""
        icons  = {"pending": "○", "processing": "►", "done": "✓", "error": "✗"}
        colors = {"pending": TEXT_DIM, "processing": PROCESSING, "done": SUCCESS, "error": ERROR}
        try:
            cur = self.queue_listbox.get(idx)
            # Заменяем первый символ-иконку
            text = cur.strip()[1:].strip()  # убираем старую иконку
            self.queue_listbox.delete(idx)
            self.queue_listbox.insert(idx, f"  {icons[status]}  {text}")
            self.queue_listbox.itemconfig(idx, fg=colors[status])
            with self._lock:
                if idx < len(self._statuses):
                    self._statuses[idx] = status
        except Exception:
            pass

    # ── Хелперы UI ───────────────────────────────────────────────────────────

    def _label(self, parent, text):
        f = tk.Frame(parent, bg=BG)
        f.pack(fill="x", pady=(6, 2))
        tk.Label(f, text=text, font=("Segoe UI", 8, "bold"), fg=ACCENT, bg=BG).pack(side="left")
        tk.Frame(f, bg=SURFACE2, height=1).pack(side="left", fill="x", expand=True, padx=(8,0), pady=5)

    def _small_btn(self, parent, text, cmd):
        b = tk.Button(parent, text=text, command=cmd,
                      bg=SURFACE2, fg=TEXT, activebackground="#333", activeforeground=TEXT,
                      font=("Segoe UI", 9), bd=0, relief="flat", cursor="hand2", pady=7)
        b.bind("<Enter>", lambda e: b.configure(bg="#333"))
        b.bind("<Leave>", lambda e: b.configure(bg=SURFACE2))
        return b

    def _style_cb(self):
        s = ttk.Style(); s.theme_use("clam")
        s.configure("TCombobox", fieldbackground=SURFACE, background=SURFACE,
                    foreground=TEXT, selectbackground=SURFACE, selectforeground=TEXT,
                    bordercolor=SURFACE2, arrowcolor=ACCENT)
        s.map("TCombobox", fieldbackground=[("readonly", SURFACE)], foreground=[("readonly", TEXT)])

    def _on_source_change(self):
        if self.source_var.get() == "url":
            self.browse_btn.pack_forget()
        else:
            self.browse_btn.pack(side="left", padx=(6, 0))

    def _browse(self):
        path = filedialog.askopenfilename(
            filetypes=[("Видео", "*.mp4 *.mov *.mkv *.avi *.webm"), ("Все файлы", "*.*")])
        if path:
            self.add_entry.set_value(path)

    def _browse_out(self):
        path = filedialog.askdirectory()
        if path:
            self.out_entry.set_value(path)

    # ── Лог ──────────────────────────────────────────────────────────────────

    def _log(self, text, tag=None):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n", tag or "")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    # ── Запуск / стоп ────────────────────────────────────────────────────────

    def _toggle(self):
        if self._running:
            self._stop()
        else:
            self._start()

    def _build_cmd(self, inp):
        out      = self.out_entry.get_value() or "output"
        chunk    = self.chunk_var.get().strip() or "120"
        model    = self.model_var.get()
        lang     = self.lang_var.get()
        fontsize = self.fontsize_var.get().strip() or "50"
        cmd = [sys.executable, SCRIPT,
               "--input", inp, "--output", out,
               "--chunk", chunk, "--model", model, "--fontsize", fontsize]
        if lang != "auto":
            cmd += ["--lang", lang]
        return cmd

    def _start(self):
        if not self._queue:
            self._log("❌ Очередь пуста — добавь видео", "error")
            return
        self._running   = True
        self._queue_idx = 0
        self.run_btn.configure(text="⏹   ОСТАНОВИТЬ", bg="#c0392b", activebackground="#922b21")
        self._clear_log()
        self._log(f"🚀 Старт очереди: {len(self._queue)} видео", "accent")
        threading.Thread(target=self._run_queue, daemon=True).start()

    def _run_queue(self):
        idx = 0
        while self._running:
            with self._lock:
                # Берём следующий pending элемент
                inp = None
                for i in range(idx, len(self._queue)):
                    if self._statuses[i] == "pending":
                        idx = i
                        inp = self._queue[i]
                        self._queue_idx = i
                        break

            if inp is None:
                break  # все обработаны

            total = len(self._queue)
            self.after(0, self._set_item_status, idx, "processing")
            self.after(0, self.queue_listbox.see, idx)
            self.after(0, self._update_count)
            self.after(0, self.progress_lbl.configure,
                       {"text": f"Обрабатывается {idx+1} из {total}: {os.path.basename(inp) if os.path.exists(inp) else inp[:50]}"})
            self.after(0, self._log, f"\n── [{idx+1}/{total}] {inp}", "info")

            success = False
            try:
                self._process = subprocess.Popen(
                    self._build_cmd(inp),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", bufsize=1)

                for line in self._process.stdout:
                    line = line.rstrip()
                    if not line:
                        continue
                    if any(x in line for x in ["✅", "🎉"]):
                        tag = "success"
                    elif any(x in line for x in ["❌", "Error", "Traceback"]):
                        tag = "error"
                    elif any(x in line for x in ["📝","🎬","✂","📐","⏱","🚀","──","🔗"]):
                        tag = "accent"
                    elif line.startswith("[") or "%" in line:
                        tag = "dim"
                    else:
                        tag = None
                    self.after(0, self._log, line, tag)

                proc = self._process
                if proc:
                    proc.wait()
                    success = proc.returncode == 0

            except Exception as e:
                self.after(0, self._log, f"❌ {e}", "error")

            status = "done" if success else "error"
            self.after(0, self._set_item_status, idx, status)
            if success:
                self.after(0, self._log, f"✅ [{idx+1}/{total}] Готово!", "success")
            else:
                self.after(0, self._log, f"❌ [{idx+1}/{total}] Ошибка", "error")

            idx += 1  # переходим к следующему

        if self._running:
            with self._lock:
                done  = self._statuses.count("done")
                total = len(self._queue)
            self.after(0, self._log, f"\n🎉 Очередь завершена: {done}/{total} успешно", "success")
            self.after(0, self.progress_lbl.configure, {"text": f"Готово: {done}/{total}"})
        self.after(0, self._finish)

    def _stop(self):
        self._running = False
        if self._process:
            self._process.terminate()
        self._log("⏹ Остановлено", "dim")
        self._finish()

    def _finish(self):
        self._running = False
        self._process = None
        self.run_btn.configure(text="▶   ЗАПУСТИТЬ ОЧЕРЕДЬ", bg=ACCENT, activebackground=ACCENT_DIM)
        self._update_count()


if __name__ == "__main__":
    app = App()
    app.mainloop()