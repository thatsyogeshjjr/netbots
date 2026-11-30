"""Tk front-end for netbots: edit experiment configs, run them, browse results.

    python gui/netbots_gui.py

Only drives the existing scripts (experiments/run.py, run_all.sh, setup.sh, tests, analysis/summarize.py,
viz/run.ps1). On Windows they run inside WSL; on Linux they run directly.
"""
import ast
import glob
import json
import math
import os
import queue
import re
import shlex
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIGS = os.path.join(ROOT, "experiments", "configs")
RESULTS = os.path.join(ROOT, "results")
LAST = os.path.join(ROOT, "gui", "last_config.json")
WIN = sys.platform == "win32"
CHOICES = {"mode": ["trace", "coupled", "ideal"], "policy": ["periodic", "event"]}
PROGRESS_RE = re.compile(r"seed=\d+\s+pdr=")  # one line per finished run, printed by experiments/run.py


def load_defaults():
    """cosim.DEFAULTS read from source: importing cosim needs mujoco, which the GUI host may lack."""
    tree = ast.parse(open(os.path.join(ROOT, "integration", "cosim.py")).read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "DEFAULTS":
            return {k.arg: ast.literal_eval(k.value) for k in node.value.keywords}
    raise RuntimeError("DEFAULTS not found in integration/cosim.py")


def variants(spec):
    # mirrors experiments/run.py:variants (not imported: run.py pulls in mujoco)
    if "sweep" in spec:
        return spec["sweep"]["values"]
    return spec.get("variants", [{"label": "base"}])


def total_runs(spec, seeds=None):
    return len(variants(spec)) * len(seeds or spec.get("seeds", [1]))


def parse_value(s):
    try:
        return json.loads(s)
    except ValueError:
        return s


def shell_cmd(script, distro):
    """argv that runs a bash script line at the repo root (inside WSL on Windows)."""
    if WIN:
        return ["wsl", "-d", distro, "--cd", ROOT, "--exec", "bash", "-lc", script]
    return ["bash", "-lc", script]


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("netbots")
        self.geometry("1100x780")
        self.defaults = load_defaults()
        self.proc, self.lines, self.done, self.total = None, queue.Queue(), 0, 0

        top = ttk.Frame(self, padding=4)
        top.pack(fill="x")
        self.distro = tk.StringVar(value="Ubuntu-24.04")
        self.py = tk.StringVar(value="$HOME/.venvs/netbots/bin/python")
        if WIN:
            ttk.Label(top, text="WSL distro").pack(side="left")
            ttk.Entry(top, textvariable=self.distro, width=16).pack(side="left", padx=4)
        ttk.Label(top, text="Python").pack(side="left")
        ttk.Entry(top, textvariable=self.py, width=40).pack(side="left", padx=4)

        bottom = ttk.Frame(self, padding=4)
        bottom.pack(side="bottom", fill="x")
        self.status = tk.StringVar(value="idle")
        self.bar = ttk.Progressbar(bottom, mode="determinate")
        self.bar.pack(side="left", fill="x", expand=True)
        ttk.Label(bottom, textvariable=self.status, width=40).pack(side="left", padx=6)

        panes = ttk.PanedWindow(self, orient="vertical")
        panes.pack(fill="both", expand=True)
        nb = ttk.Notebook(panes)
        self.log = ScrolledText(panes, height=10, font=("Courier", 9))
        panes.add(nb, weight=3)
        panes.add(self.log, weight=1)
        nb.add(self.experiment_tab(nb), text="Experiment")
        nb.add(self.results_tab(nb), text="Results")
        self.refresh_configs()
        self.after(100, self.pump)

    # ---- experiment tab -------------------------------------------------------------------------
    def experiment_tab(self, parent):
        f = ttk.Frame(parent, padding=6)
        left = ttk.Frame(f)
        left.pack(side="left", fill="y")
        ttk.Label(left, text="Configs (experiments/configs)").pack(anchor="w")
        self.cfg_list = tk.Listbox(left, width=24, exportselection=False)
        self.cfg_list.pack(fill="y", expand=True)
        self.cfg_list.bind("<<ListboxSelect>>", lambda e: self.open_config())
        ttk.Button(left, text="Save as...", command=self.save_as).pack(fill="x", pady=2)

        form = ttk.Frame(f, padding=(12, 0))
        form.pack(side="left", fill="both", expand=True)
        self.name, self.seeds = tk.StringVar(), tk.StringVar()
        ttk.Label(form, text="name").grid(row=0, column=0, sticky="w")
        ttk.Entry(form, textvariable=self.name, width=20).grid(row=0, column=1, sticky="w")
        ttk.Label(form, text="seeds").grid(row=0, column=2, sticky="w", padx=(12, 0))
        ttk.Entry(form, textvariable=self.seeds, width=20).grid(row=0, column=3, sticky="w")

        ttk.Label(form, text="Base parameters (blank = cosim default)").grid(row=1, column=0, columnspan=4, sticky="w", pady=(8, 2))
        self.base = {}
        for i, (k, d) in enumerate(self.defaults.items()):
            r, c = 2 + i // 2, (i % 2) * 2
            ttk.Label(form, text=f"{k}  [{d}]").grid(row=r, column=c, sticky="w", padx=(0 if c == 0 else 12, 4))
            self.base[k] = tk.StringVar()
            w = ttk.Combobox(form, textvariable=self.base[k], values=CHOICES[k], width=18) if k in CHOICES \
                else ttk.Entry(form, textvariable=self.base[k], width=20)
            w.grid(row=r, column=c + 1, sticky="w", pady=1)
        r = 3 + len(self.defaults) // 2

        ttk.Label(form, text="Sweep param").grid(row=r, column=0, sticky="w", pady=(8, 0))
        self.sweep_param, self.sweep_vals = tk.StringVar(), tk.StringVar()
        ttk.Combobox(form, textvariable=self.sweep_param, values=[""] + list(self.defaults), width=18).grid(row=r, column=1, sticky="w", pady=(8, 0))
        ttk.Label(form, text="values (comma)").grid(row=r, column=2, sticky="w", padx=(12, 0), pady=(8, 0))
        ttk.Entry(form, textvariable=self.sweep_vals, width=30).grid(row=r, column=3, sticky="w", pady=(8, 0))
        ttk.Label(form, text="or Variants (JSON list of {label, overrides...}; leave sweep blank)").grid(row=r + 1, column=0, columnspan=4, sticky="w", pady=(8, 0))
        self.var_text = tk.Text(form, height=7, width=90, font=("Courier", 9))
        self.var_text.grid(row=r + 2, column=0, columnspan=4, sticky="we")

        run = ttk.LabelFrame(form, text="Run", padding=4)
        run.grid(row=r + 3, column=0, columnspan=4, sticky="we", pady=8)
        self.o_seeds, self.o_dur = tk.StringVar(), tk.StringVar()
        ttk.Label(run, text="quick override: seeds").pack(side="left")
        ttk.Entry(run, textvariable=self.o_seeds, width=8).pack(side="left", padx=2)
        ttk.Label(run, text="duration s").pack(side="left")
        ttk.Entry(run, textvariable=self.o_dur, width=6).pack(side="left", padx=2)
        for text, cmd in [("Run", self.run_one), ("Run all 7", self.run_all), ("Tests", self.run_tests),
                          ("Summarize", self.summarize), ("Setup ns-3", self.setup), ("Stop", self.stop)]:
            ttk.Button(run, text=text, command=cmd).pack(side="left", padx=2)
        return f

    def refresh_configs(self):
        self.cfg_list.delete(0, "end")
        for p in sorted(glob.glob(os.path.join(CONFIGS, "*.json"))):
            self.cfg_list.insert("end", os.path.basename(p))

    def open_config(self):
        sel = self.cfg_list.curselection()
        if sel:
            self.load_spec(json.load(open(os.path.join(CONFIGS, self.cfg_list.get(sel[0])))))

    def load_spec(self, spec):
        self.name.set(spec.get("name", ""))
        self.seeds.set(" ".join(map(str, spec.get("seeds", [1]))))
        base = spec.get("base", {})
        for k, v in self.base.items():
            v.set("" if k not in base else base[k] if isinstance(base[k], str) else json.dumps(base[k]))
        sw = spec.get("sweep", {})
        self.sweep_param.set(sw.get("param", ""))
        self.sweep_vals.set(", ".join(json.dumps(v) for v in sw.get("values", [])))
        self.var_text.delete("1.0", "end")
        if "variants" in spec:
            self.var_text.insert("1.0", json.dumps(spec["variants"], indent=1))

    def form_spec(self):
        """Spec dict from the form; raises ValueError with a readable message."""
        if not re.fullmatch(r"[\w.-]+", self.name.get()):
            raise ValueError("name must be letters, digits, _ . - (it becomes results/<name>)")
        spec = {"name": self.name.get(), "seeds": [int(s) for s in self.seeds.get().replace(",", " ").split()] or [1],
                "base": {k: parse_value(v.get().strip()) for k, v in self.base.items() if v.get().strip()}}
        txt = self.var_text.get("1.0", "end").strip()
        if self.sweep_param.get() and txt:
            raise ValueError("use either a sweep or variants, not both")
        if self.sweep_param.get():
            vals = [parse_value(v.strip()) for v in self.sweep_vals.get().split(",") if v.strip()]
            if not vals:
                raise ValueError("sweep needs at least one value")
            spec["sweep"] = {"param": self.sweep_param.get(), "values": vals}
        elif txt:
            spec["variants"] = json.loads(txt)
            if not all(isinstance(v, dict) and "label" in v for v in spec["variants"]):
                raise ValueError("every variant needs a \"label\"")
        return spec

    def checked_spec(self):
        try:
            return self.form_spec()
        except ValueError as e:
            messagebox.showerror("Invalid config", str(e))

    def save_as(self):
        spec = self.checked_spec()
        if not spec:
            return
        p = filedialog.asksaveasfilename(initialdir=CONFIGS, initialfile=spec["name"] + ".json", defaultextension=".json")
        if p:
            json.dump(spec, open(p, "w"), indent=1)
            self.refresh_configs()
            self.say(f"saved {p}")

    def overrides(self):
        seeds = self.o_seeds.get().replace(",", " ").split()
        args = (["--seeds", *seeds] if seeds else []) + (["--duration", self.o_dur.get()] if self.o_dur.get().strip() else [])
        return " ".join(shlex.quote(a) for a in args), [int(s) for s in seeds]

    def run_one(self):
        spec = self.checked_spec()
        if not spec:
            return
        json.dump(spec, open(LAST, "w"), indent=1)  # snapshot; results/<name>/meta.json records the spec anyway
        extra, seeds = self.overrides()
        self.launch(f"{self.py.get()} -u experiments/run.py gui/last_config.json {extra}", total_runs(spec, seeds), f"run {spec['name']}")

    def run_all(self):
        extra, seeds = self.overrides()
        names = ["baseline", "latency", "loss", "jitter", "load", "robots", "policy"]  # as in run_all.sh
        total = sum(total_runs(json.load(open(os.path.join(CONFIGS, n + ".json"))), seeds) for n in names)
        self.launch(f"PY={self.py.get()} PYTHONUNBUFFERED=1 bash experiments/run_all.sh {extra}", total, "run all")

    def run_tests(self):
        self.launch(f"{self.py.get()} -m unittest discover -s tests -t . -v", 0, "tests")

    def summarize(self):
        self.launch(f"{self.py.get()} analysis/summarize.py", 0, "summarize")

    def setup(self):
        if messagebox.askyesno("Setup", "Run setup.sh (downloads and builds ns-3, creates the venv)?\n"
                               "apt prerequisites from the README must already be installed."):
            self.launch("bash setup.sh", 0, "setup")

    # ---- results tab ----------------------------------------------------------------------------
    def results_tab(self, parent):
        f = ttk.Frame(parent, padding=6)
        col = ttk.Frame(f)
        col.pack(side="left", fill="y")
        ttk.Button(col, text="Refresh", command=self.refresh_results).pack(fill="x")
        self.exp_list = tk.Listbox(col, width=18, height=10, exportselection=False)
        self.exp_list.pack(fill="x", pady=2)
        self.exp_list.bind("<<ListboxSelect>>", lambda e: self.open_experiment())
        ttk.Label(col, text="Plots").pack(anchor="w")
        self.png_list = tk.Listbox(col, width=18, height=8, exportselection=False)
        self.png_list.pack(fill="x")
        self.png_list.bind("<<ListboxSelect>>", lambda e: self.show_png())
        ttk.Label(col, text="Runs").pack(anchor="w")
        self.run_list = tk.Listbox(col, width=18, height=10, exportselection=False)
        self.run_list.pack(fill="both", expand=True)
        ttk.Button(col, text="Open folder", command=self.open_folder).pack(fill="x", pady=2)
        if WIN:
            ttk.Button(col, text="Replay run (Lichtblick)", command=self.replay).pack(fill="x")
        self.img_label = ttk.Label(f, anchor="center")
        self.img_label.pack(side="left", fill="both", expand=True)
        self.refresh_results()
        return f

    def sel(self, lb):
        s = lb.curselection()
        return lb.get(s[0]) if s else None

    def refresh_results(self):
        self.exp_list.delete(0, "end")
        for d in sorted(glob.glob(os.path.join(RESULTS, "*", "summary.csv"))):
            self.exp_list.insert("end", os.path.basename(os.path.dirname(d)))

    def open_experiment(self):
        exp = os.path.join(RESULTS, self.sel(self.exp_list))
        self.png_list.delete(0, "end")
        self.run_list.delete(0, "end")
        for p in sorted(glob.glob(os.path.join(exp, "*.png"))):
            self.png_list.insert("end", os.path.basename(p))
        for p in sorted(os.path.relpath(p, exp).replace("\\", "/") for p in glob.glob(os.path.join(exp, "*", "seed*"))):
            self.run_list.insert("end", p)

    def show_png(self):
        img = tk.PhotoImage(file=os.path.join(RESULTS, self.sel(self.exp_list), self.sel(self.png_list)))
        k = max(1, math.ceil(max(img.width() / max(self.img_label.winfo_width(), 1),
                                 img.height() / max(self.img_label.winfo_height(), 1))))
        self.img = img.subsample(k)  # keep a reference or Tk drops the image
        self.img_label.configure(image=self.img)

    def open_folder(self):
        exp, run = self.sel(self.exp_list), self.sel(self.run_list)
        p = os.path.join(RESULTS, *(x for x in (exp, run) if x))
        os.startfile(p) if WIN else subprocess.Popen(["xdg-open", p])

    def replay(self):
        exp, run = self.sel(self.exp_list), self.sel(self.run_list)
        if not run:
            return messagebox.showinfo("Replay", "select a run first")
        self.say("serving at http://localhost:8080 (Stop to end); needs the netbots-viz distro from viz/sandbox.ps1")
        self.launch_argv(["powershell", "-ExecutionPolicy", "Bypass", "-File", os.path.join(ROOT, "viz", "run.ps1"),
                          "-Runs", f"{exp}/{run}", "-Capture", "serve"], 0, f"replay {exp}/{run}")

    # ---- process handling -----------------------------------------------------------------------
    def say(self, text):
        self.log.insert("end", text + "\n")
        self.log.see("end")

    def launch(self, script, total, what):
        self.launch_argv(shell_cmd(script, self.distro.get()), total, what)

    def launch_argv(self, argv, total, what):
        if self.proc and self.proc.poll() is None:
            return messagebox.showwarning("Busy", "a job is already running; Stop it first")
        self.say(f"$ {' '.join(argv)}")
        self.done, self.total, self.what = 0, total, what
        self.bar.configure(mode="determinate" if total else "indeterminate", maximum=max(total, 1), value=0)
        if not total:
            self.bar.start(15)
        self.status.set(f"{what}: running")
        kw = dict(creationflags=subprocess.CREATE_NO_WINDOW) if WIN else dict(start_new_session=True)
        self.proc = subprocess.Popen(argv, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, encoding="utf-8", errors="replace", **kw)
        threading.Thread(target=self.reader, args=(self.proc,), daemon=True).start()

    def reader(self, proc):
        for line in proc.stdout:
            self.lines.put(line.rstrip("\n"))
        self.lines.put((proc.wait(),))

    def pump(self):
        while not self.lines.empty():
            item = self.lines.get()
            if isinstance(item, tuple):
                self.bar.stop()
                self.bar.configure(mode="determinate", value=self.bar["maximum"] if item[0] == 0 else self.done)
                self.status.set(f"{self.what}: {'done' if item[0] == 0 else f'failed (exit {item[0]})'}")
                self.refresh_results()
                continue
            self.say(item)
            if self.total and PROGRESS_RE.search(item):
                self.done += 1
                self.bar.configure(value=self.done)
                self.status.set(f"{self.what}: {self.done}/{self.total} runs")
        self.after(100, self.pump)

    def stop(self):
        if not (self.proc and self.proc.poll() is None):
            return
        if WIN:  # killing wsl.exe does not reliably kill the Linux side
            subprocess.run(["wsl", "-d", self.distro.get(), "--exec", "pkill", "-f",
                            "experiments/run|run_all.sh|ns3.*netbots|unittest|setup.sh"], creationflags=subprocess.CREATE_NO_WINDOW)
            if self.what.startswith("replay"):
                subprocess.run(["wsl", "-d", "netbots-viz", "-u", "root", "--exec", "pkill", "-f", "sandbox_run.sh|serve.py"],
                               creationflags=subprocess.CREATE_NO_WINDOW)
            self.proc.terminate()
        else:
            os.killpg(self.proc.pid, 15)
        self.say("stopped")


if __name__ == "__main__":
    App().mainloop()
