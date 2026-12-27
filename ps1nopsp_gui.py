#!/usr/bin/env python3
"""
PS1noPSP — GUI para converter jogos de PS1 para o formato EBOOT.PBP
do PSP e instalar direto no cartão de memória.

Usa o pop-fe (https://github.com/sahlberg/pop-fe, LGPL-2.1) por baixo,
empacotado junto com todas as dependências (atracdenc, chdman, ffmpeg,
binmerge, cue2cu2, libcrypt-patcher). Interface caseira em Tkinter,
sem precisar instalar nada no sistema.

O PSP precisa estar com custom firmware (PRO, ARK-4 etc.) e conectado
via USB (ou o cartão montado no PC). No PSP, o jogo aparece em
Jogo -> Memory Stick.

Criado pela Teto 💖 — assistente do Victor.

Uso:
    ./PS1noPSP-x86_64.AppImage
    ./PS1noPSP-x86_64.AppImage --version

Converta apenas imagens de jogos seus (dos seus próprios discos).
"""

import os
import queue
import shlex
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

APP_NAME = "PS1noPSP"
VERSION = "1.1.1"
LOGO_FILE = "ps1nopsp_logo.png"
GAME_EXTS = {".cue", ".bin", ".ccd", ".chd", ".zip", ".img"}

# Identidade visual própria do PS1noPSP: tema escuro retrô-gamer,
# fundo azul-marinho/grafite com acentos roxo e ciano (clima PS1/PSP)
# e cartões estilo console clássico. Diferente do BaixaPlaylist de
# propósito — cada app da Teto com a sua cara.
BG = "#12142B"          # fundo da janela (azul-marinho escuro)
CARD = "#1C1F3D"        # cartões das seções
CARD_BORDER = "#3B3F6B" # borda dos cartões
TEXT = "#F2F3FA"        # texto principal (quase branco)
MUTED = "#A7ABD0"       # texto secundário (lavanda acinzentado)
PURPLE = "#7C3AED"      # acento roxo (botão principal, seleção)
PURPLE_DARK = "#6D28D9" # roxo ao passar o mouse / clicar
CYAN = "#22D3EE"        # acento ciano (títulos de seção, destaques)
CYAN_SOFT = "#7DD3FC"   # ciano claro para títulos
INPUT_BG = "#14162E"    # fundo da lista de arquivos e do campo de pasta
LOG_BG = "#0D0F24"      # fundo do registro (terminal retrô)
LOG_FG = "#B8F1FF"      # texto do registro
BUTTON_BG = "#2A2E55"   # botões comuns
BUTTON_ACTIVE = "#3B3F6B"
SUCCESS = "#4ADE80"
ERROR = "#FF6B81"


def resource_path(*parts):
    """Acha um arquivo embutido: PyInstaller, AppDir ou pasta do script."""
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass).joinpath(*parts))
    appdir = os.environ.get("APPDIR")
    if appdir:
        candidates.append(Path(appdir).joinpath(*parts))
    candidates.append(Path(__file__).resolve().parent.joinpath(*parts))
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def self_command():
    """Comando para reinvocar este próprio programa (modos internos)."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, str(Path(__file__).resolve())]


# ---------------------------------------------------------------------------
# Modos internos (usados pela própria GUI para rodar o pop-fe empacotado)
# ---------------------------------------------------------------------------

def run_pop_fe(args):
    """Roda o pop-fe empacotado com os argumentos recebidos."""
    popfe_dir = resource_path("bundle", "pop-fe")
    sys.path.insert(0, str(popfe_dir))
    sys.argv = ["pop-fe.py"] + args
    import runpy
    try:
        runpy.run_path(str(popfe_dir / "pop-fe.py"), run_name="__main__")
    except SystemExit as exc:
        raise
    except Exception:
        import traceback
        traceback.print_exc()
        return 1
    return 0


def run_script(args):
    """Roda um script Python empacotado (binmerge, cue2cu2...).

    O pop-fe chama `python3 binmerge/binmerge` etc.; a GUI coloca um
    shim de `python3` no PATH que cai aqui, usando o interpretador
    embutido no AppImage em vez do Python do sistema.
    """
    if not args:
        print("run-script: nenhum script informado", file=sys.stderr)
        return 2
    script = Path(args[0])
    sys.argv = [str(script)] + args[1:]
    sys.path.insert(0, str(script.resolve().parent))
    import runpy
    try:
        runpy.run_path(str(script), run_name="__main__")
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 0
    return 0


def wget_shim(args):
    """wget mínimo: o pop-fe usa `wget -q <url> -O <arquivo>` p/ capas."""
    url = None
    outfile = None
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "-O" and i + 1 < len(args):
            outfile = args[i + 1]
            i += 2
        elif arg.startswith("-"):
            i += 1
        else:
            url = arg
            i += 1
    if not url or not outfile:
        print("wget-shim: uso: wget -q <url> -O <arquivo>", file=sys.stderr)
        return 2
    import urllib.request
    request = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (PS1noPSP)"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = response.read()
    except Exception as exc:
        print(f"wget-shim: falha ao baixar {url}: {exc}", file=sys.stderr)
        return 1
    Path(outfile).write_bytes(data)
    return 0


# ---------------------------------------------------------------------------
# Conversão
# ---------------------------------------------------------------------------

def prepare_workdir():
    """Pasta temporária gravável com links para o pop-fe empacotado.

    O pop-fe cria arquivos temporários no diretório atual e chama
    ferramentas por caminho relativo (./atracdenc/src/atracdenc, ./lcp,
    binmerge/binmerge...), então o cwd da conversão é uma pasta
    temporária com symlinks para a árvore empacotada (somente leitura
    dentro do AppImage).
    """
    workdir = Path(tempfile.mkdtemp(prefix="ps1nopsp-"))
    popfe_dir = resource_path("bundle", "pop-fe")
    for entry in popfe_dir.iterdir():
        (workdir / entry.name).symlink_to(entry)

    # Shims para os comandos externos que o pop-fe chama pelo nome.
    shim_dir = workdir / ".ps1nopsp-bin"
    shim_dir.mkdir()
    self_cmd = " ".join(shlex.quote(part) for part in self_command())
    shims = {
        "python3": f'exec {self_cmd} --run-script "$@"',
        "python": f'exec {self_cmd} --run-script "$@"',
        "wget": f'exec {self_cmd} --wget-shim "$@"',
    }
    for name, body in shims.items():
        shim = shim_dir / name
        shim.write_text(f"#!/bin/sh\n{body}\n")
        shim.chmod(0o755)
    return workdir, shim_dir


def conversion_env(shim_dir):
    env = dict(os.environ)
    bin_dir = resource_path("bundle", "bin")
    lib_dir = resource_path("bundle", "lib")
    env["PATH"] = os.pathsep.join(
        [str(shim_dir), str(bin_dir), env.get("PATH", "")])
    env["LD_LIBRARY_PATH"] = os.pathsep.join(
        [str(lib_dir), env.get("LD_LIBRARY_PATH", "")]).rstrip(os.pathsep)
    env["PYTHONUNBUFFERED"] = "1"
    return env


# ---------------------------------------------------------------------------
# Interface gráfica
# ---------------------------------------------------------------------------

class PS1noPSPApp:
    def __init__(self, root):
        self.root = root
        self.files = []
        self.log_queue = queue.Queue()
        self.converting = False

        root.title(f"{APP_NAME} — jogos de PS1 no seu PSP")
        root.minsize(700, 660)
        root.geometry("780x960")
        root.configure(bg=BG)

        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=CARD,
                        bordercolor=CARD_BORDER, borderwidth=1,
                        relief="solid")
        style.configure("TLabel", background=BG,
                        foreground=TEXT, font=("TkDefaultFont", 10))
        style.configure("Card.TLabel", background=CARD,
                        foreground=TEXT, font=("TkDefaultFont", 10))
        style.configure("Title.TLabel", font=("TkDefaultFont", 22, "bold"),
                        foreground=TEXT)
        style.configure("Subtitle.TLabel", font=("TkDefaultFont", 10),
                        foreground="#C4B5FD")
        style.configure("Shapes.TLabel", font=("TkDefaultFont", 16, "bold"),
                        foreground=CYAN)
        style.configure("Section.TLabel", background=CARD,
                        font=("TkDefaultFont", 11, "bold"),
                        foreground=CYAN_SOFT)
        style.configure("Hint.TLabel", background=CARD,
                        font=("TkDefaultFont", 9), foreground=MUTED)
        style.configure("Footer.TLabel", font=("TkDefaultFont", 9),
                        foreground=MUTED)
        style.configure("Status.TLabel", background=BG,
                        font=("TkDefaultFont", 10, "bold"))
        for widget in ("TRadiobutton", "TCheckbutton"):
            style.configure(widget, background=CARD, foreground=TEXT,
                            font=("TkDefaultFont", 10),
                            indicatorbackground=INPUT_BG,
                            indicatorforeground=CYAN)
            style.map(widget,
                      background=[("active", CARD)],
                      foreground=[("disabled", MUTED)])
        style.configure("TButton", font=("TkDefaultFont", 10), padding=6,
                        background=BUTTON_BG, foreground=TEXT,
                        bordercolor=CARD_BORDER, relief="flat")
        style.map("TButton",
                  background=[("active", BUTTON_ACTIVE),
                              ("disabled", "#23264A")],
                  foreground=[("disabled", MUTED)])
        style.configure("Convert.TButton",
                        font=("TkDefaultFont", 13, "bold"),
                        background=PURPLE, foreground="#FFFFFF",
                        bordercolor=CYAN, borderwidth=2, padding=12,
                        relief="flat")
        style.map("Convert.TButton",
                  background=[("active", PURPLE_DARK),
                              ("disabled", "#3B3F6B")],
                  foreground=[("disabled", MUTED)])
        style.configure("TEntry", fieldbackground=INPUT_BG,
                        foreground=TEXT, insertcolor=CYAN,
                        bordercolor=CARD_BORDER)
        style.map("TEntry",
                  fieldbackground=[("disabled", "#191C38")],
                  foreground=[("disabled", MUTED)])
        style.configure("Vertical.TScrollbar", background=BUTTON_BG,
                        troughcolor=INPUT_BG, bordercolor=CARD_BORDER,
                        darkcolor=BUTTON_BG, lightcolor=BUTTON_BG,
                        arrowcolor=TEXT, relief="flat")
        style.map("Vertical.TScrollbar",
                  background=[("active", BUTTON_ACTIVE),
                              ("!active", BUTTON_BG)])

        main = ttk.Frame(root, padding=16)
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)

        self._build_header(main)
        self._build_files(main)
        self._build_destination(main)
        self._build_convert(main)
        self._build_log(main)

        footer = ttk.Label(
            main, style="Footer.TLabel", anchor="center",
            text="Feito com 💖 pela Teto — assistente do Victor  •  "
                 "conversão pelo pop-fe (LGPL-2.1)")
        footer.grid(row=6, column=0, sticky="ew", pady=(10, 0))

        self.root.after(100, self._drain_log)

    # -- construção das seções -------------------------------------------

    def _build_header(self, parent):
        header = ttk.Frame(parent)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)

        logo_path = resource_path(LOGO_FILE)
        if logo_path.exists():
            try:
                image = tk.PhotoImage(file=str(logo_path))
                self.root.iconphoto(True, image)
                # Logo é 512x512; reduz para ~110px na interface.
                factor = max(1, image.width() // 110)
                self.logo_image = image.subsample(factor, factor)
                ttk.Label(header, image=self.logo_image).grid(
                    row=0, column=0, rowspan=2, padx=(0, 14))
            except tk.TclError:
                self.logo_image = None

        ttk.Label(header, text=APP_NAME, style="Title.TLabel").grid(
            row=0, column=1, sticky="sw")
        ttk.Label(
            header, style="Subtitle.TLabel",
            text="Converte jogos de PS1 para EBOOT.PBP e instala no PSP\n"
                 "criado pela Teto 💖").grid(row=1, column=1, sticky="nw")
        ttk.Label(header, text="△ ○ ✕ □", style="Shapes.TLabel").grid(
            row=0, column=2, rowspan=2, sticky="e", padx=(10, 4))

    def _build_files(self, parent):
        frame = ttk.Frame(parent, style="Card.TFrame", padding=14)
        frame.grid(row=1, column=0, sticky="ew", pady=(16, 0))
        frame.columnconfigure(0, weight=1)

        ttk.Label(frame, text="△  1. Arquivos do jogo",
                  style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            frame, style="Hint.TLabel", wraplength=680,
            text="Formatos: .cue, .bin, .ccd, .chd ou .zip. "
                 "Jogo de vários discos? Adicione um arquivo por disco, "
                 "na ordem (disco 1, disco 2...) — vira um EBOOT só. "
                 "Se tiver .cue + .bin, adicione só o .cue.").grid(
            row=1, column=0, sticky="w", pady=(2, 6))

        list_frame = ttk.Frame(frame, style="Card.TFrame")
        list_frame.grid(row=2, column=0, sticky="ew")
        list_frame.columnconfigure(0, weight=1)

        self.file_list = tk.Listbox(
            list_frame, height=5, font=("TkDefaultFont", 10),
            bg=INPUT_BG, fg=TEXT, selectbackground=PURPLE,
            selectforeground="#FFFFFF", activestyle="none", bd=0,
            highlightthickness=1, highlightbackground=CARD_BORDER,
            highlightcolor=CYAN)
        self.file_list.grid(row=0, column=0, sticky="ew")
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical",
                                  command=self.file_list.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.file_list.configure(yscrollcommand=scrollbar.set)

        buttons = ttk.Frame(frame, style="Card.TFrame")
        buttons.grid(row=3, column=0, sticky="w", pady=(6, 0))
        ttk.Button(buttons, text="➕ Adicionar arquivos",
                   command=self.add_files).pack(side="left")
        ttk.Button(buttons, text="⬆", width=3,
                   command=lambda: self.move_file(-1)).pack(
            side="left", padx=(8, 0))
        ttk.Button(buttons, text="⬇", width=3,
                   command=lambda: self.move_file(1)).pack(side="left")
        ttk.Button(buttons, text="Remover selecionado",
                   command=self.remove_file).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="Limpar",
                   command=self.clear_files).pack(side="left", padx=(8, 0))

    def _build_destination(self, parent):
        frame = ttk.Frame(parent, style="Card.TFrame", padding=14)
        frame.grid(row=2, column=0, sticky="ew", pady=(14, 0))
        frame.columnconfigure(0, weight=1)

        ttk.Label(frame, text="○  2. Destino (PSP)",
                  style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            frame, style="Hint.TLabel", wraplength=680,
            text="Conecte o PSP via USB (ou monte o cartão no PC). "
                 "O PSP precisa estar com custom firmware "
                 "(PRO, ARK-4 etc.) para rodar o jogo convertido.").grid(
            row=1, column=0, sticky="w", pady=(2, 6))

        self.dest_mode = tk.StringVar(value="auto")
        ttk.Radiobutton(
            frame, text="Detectar o PSP automaticamente",
            variable=self.dest_mode, value="auto",
            command=self._dest_mode_changed).grid(
            row=2, column=0, sticky="w")
        ttk.Radiobutton(
            frame, text="Escolher a pasta raiz do cartão do PSP:",
            variable=self.dest_mode, value="manual",
            command=self._dest_mode_changed).grid(
            row=3, column=0, sticky="w", pady=(4, 0))

        manual = ttk.Frame(frame, style="Card.TFrame")
        manual.grid(row=4, column=0, sticky="ew", padx=(24, 0), pady=(4, 0))
        manual.columnconfigure(0, weight=1)
        self.dest_entry = ttk.Entry(manual, font=("TkDefaultFont", 10))
        self.dest_entry.grid(row=0, column=0, sticky="ew")
        self.dest_browse = ttk.Button(manual, text="Procurar...",
                                      command=self.browse_destination)
        self.dest_browse.grid(row=0, column=1, padx=(8, 0))

        self.use_cdda = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            frame, variable=self.use_cdda,
            text="Manter áudio CDDA sem converter para ATRAC3 (avançado)"
            ).grid(row=5, column=0, sticky="w", pady=(8, 0))

        self._dest_mode_changed()

    def _build_convert(self, parent):
        self.convert_button = ttk.Button(
            parent, text="🎮 Converter e instalar no PSP",
            style="Convert.TButton", command=self.start_conversion)
        self.convert_button.grid(row=3, column=0, sticky="ew", pady=(18, 0))

        self.status_label = ttk.Label(parent, text="", anchor="center",
                                      style="Status.TLabel")
        self.status_label.grid(row=4, column=0, sticky="ew", pady=(8, 0))

    def _build_log(self, parent):
        parent.rowconfigure(5, weight=1)
        frame = ttk.Frame(parent, style="Card.TFrame", padding=14)
        frame.grid(row=5, column=0, sticky="nsew", pady=(6, 0))
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

        ttk.Label(frame, text="✕  Registro da conversão",
                  style="Section.TLabel").grid(row=0, column=0, sticky="w")
        self.log_text = scrolledtext.ScrolledText(
            frame, height=10, font=("TkFixedFont", 9), wrap="word",
            bg=LOG_BG, fg=LOG_FG, insertbackground=CYAN,
            state="disabled", bd=0,
            highlightthickness=1, highlightbackground=CARD_BORDER,
            highlightcolor=CYAN)
        self.log_text.grid(row=1, column=0, sticky="nsew", pady=(4, 0))

    # -- arquivos ---------------------------------------------------------

    def add_files(self):
        paths = filedialog.askopenfilenames(
            title="Escolha os arquivos do jogo de PS1",
            filetypes=[
                ("Imagens de jogo PS1", "*.cue *.bin *.ccd *.chd *.zip *.img"),
                ("Todos os arquivos", "*.*"),
            ])
        for path in paths:
            if path not in self.files:
                self.files.append(path)
        self._refresh_file_list()

    def remove_file(self):
        selection = self.file_list.curselection()
        if not selection:
            return
        del self.files[selection[0]]
        self._refresh_file_list()

    def clear_files(self):
        self.files = []
        self._refresh_file_list()

    def move_file(self, delta):
        selection = self.file_list.curselection()
        if not selection:
            return
        index = selection[0]
        new_index = index + delta
        if 0 <= new_index < len(self.files):
            self.files[index], self.files[new_index] = (
                self.files[new_index], self.files[index])
            self._refresh_file_list()
            self.file_list.selection_set(new_index)

    def _refresh_file_list(self):
        self.file_list.delete(0, "end")
        for index, path in enumerate(self.files, start=1):
            label = f"Disco {index}: {Path(path).name}" \
                if len(self.files) > 1 else Path(path).name
            self.file_list.insert("end", label)

    # -- destino ----------------------------------------------------------

    def _dest_mode_changed(self):
        state = "normal" if self.dest_mode.get() == "manual" else "disabled"
        self.dest_entry.configure(state=state)
        self.dest_browse.configure(state=state)

    def browse_destination(self):
        folder = filedialog.askdirectory(
            title="Pasta raiz do cartão do PSP (a que contém a pasta PSP)")
        if folder:
            self.dest_entry.delete(0, "end")
            self.dest_entry.insert(0, folder)

    # -- conversão --------------------------------------------------------

    def start_conversion(self):
        if self.converting:
            return
        if not self.files:
            messagebox.showwarning(
                APP_NAME, "Adicione pelo menos um arquivo de jogo primeiro.")
            return
        for path in self.files:
            if not Path(path).is_file():
                messagebox.showerror(
                    APP_NAME, f"Arquivo não encontrado:\n{path}")
                return

        # .cue + .bin do mesmo disco selecionados juntos = disco duplicado.
        stems = {}
        for path in self.files:
            p = Path(path)
            stems.setdefault((str(p.parent), p.stem.lower()), set()).add(
                p.suffix.lower())
        duplicated = [stem for (_parent, stem), exts in stems.items()
                      if ".cue" in exts and (".bin" in exts or ".img" in exts)]
        if duplicated:
            proceed = messagebox.askyesno(
                APP_NAME,
                "Você selecionou o .cue e o .bin do mesmo disco "
                f"({', '.join(duplicated)}). Normalmente basta o .cue — "
                "selecionar os dois trata como se fossem dois discos.\n\n"
                "Converter mesmo assim?")
            if not proceed:
                return

        if self.dest_mode.get() == "manual":
            dest = self.dest_entry.get().strip()
            if not dest or not Path(dest).is_dir():
                messagebox.showwarning(
                    APP_NAME,
                    "Escolha uma pasta de destino válida (a raiz do "
                    "cartão do PSP) ou use a detecção automática.")
                return
            psp_dir = dest
        else:
            psp_dir = "auto"

        self.converting = True
        self.convert_button.configure(state="disabled",
                                      text="Convertendo...")
        self.status_label.configure(text="Convertendo, aguarde...",
                                    foreground=CYAN)
        self._log("\n" + "=" * 60)
        self._log("Iniciando conversão...")
        for index, path in enumerate(self.files, start=1):
            self._log(f"  Disco {index}: {path}")
        self._log(f"  Destino: {'PSP detectado automaticamente' if psp_dir == 'auto' else psp_dir}")

        thread = threading.Thread(
            target=self._convert_worker, args=(psp_dir,), daemon=True)
        thread.start()

    def _convert_worker(self, psp_dir):
        workdir = None
        try:
            workdir, shim_dir = prepare_workdir()
            args = self_command() + ["--run-pop-fe",
                                     f"--psp-dir={psp_dir}"]
            if self.use_cdda.get():
                args.append("--psp-use-cdda")
            args += self.files

            process = subprocess.Popen(
                args, cwd=str(workdir), env=conversion_env(shim_dir),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1)
            for line in process.stdout:
                self.log_queue.put(("log", line.rstrip("\n")))
            returncode = process.wait()
        except Exception as exc:
            self.log_queue.put(("log", f"Erro ao iniciar a conversão: {exc}"))
            returncode = 1
        finally:
            if workdir is not None:
                import shutil
                shutil.rmtree(workdir, ignore_errors=True)
        self.log_queue.put(("done", returncode))

    def _conversion_finished(self, returncode):
        self.converting = False
        self.convert_button.configure(
            state="normal", text="🎮 Converter e instalar no PSP")
        if returncode == 0:
            self.status_label.configure(
                text="✅ Pronto! Jogo instalado no PSP.",
                foreground=SUCCESS)
            self._log("✅ Conversão concluída! No PSP, abra "
                      "Jogo -> Memory Stick para jogar.")
            messagebox.showinfo(
                APP_NAME,
                "Conversão concluída! 🎮\n\n"
                "O jogo foi instalado no PSP. Lá, abra "
                "Jogo -> Memory Stick para jogar.")
        else:
            self.status_label.configure(
                text="❌ A conversão falhou. Veja o registro abaixo.",
                foreground=ERROR)
            self._log("❌ A conversão falhou. Confira no registro acima "
                      "se o PSP está conectado, se a pasta de destino "
                      "está certa e se o arquivo do jogo é válido.")
            messagebox.showerror(
                APP_NAME,
                "A conversão falhou. 😢\n\n"
                "Confira no registro da conversão o que aconteceu. "
                "Causas comuns: PSP não conectado/não detectado, "
                "pasta de destino errada ou arquivo de jogo inválido.")

    # -- log --------------------------------------------------------------

    def _log(self, message):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", message + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _drain_log(self):
        try:
            while True:
                kind, payload = self.log_queue.get_nowait()
                if kind == "log":
                    self._log(payload)
                elif kind == "done":
                    self._conversion_finished(payload)
        except queue.Empty:
            pass
        self.root.after(100, self._drain_log)


def self_test(args):
    """Conversão headless pelo mesmo caminho da GUI (diagnóstico).

    Uso: PS1noPSP --self-test <pasta-do-psp|auto> <arquivo> [arquivo...]
    """
    if len(args) < 2:
        print("uso: --self-test <pasta-do-psp|auto> <arquivo> [...]",
              file=sys.stderr)
        return 2
    psp_dir, files = args[0], args[1:]
    workdir, shim_dir = prepare_workdir()
    try:
        cmd = self_command() + ["--run-pop-fe", f"--psp-dir={psp_dir}"] + files
        process = subprocess.Popen(
            cmd, cwd=str(workdir), env=conversion_env(shim_dir),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in process.stdout:
            print(line, end="")
        return process.wait()
    finally:
        import shutil
        shutil.rmtree(workdir, ignore_errors=True)


def main(argv):
    if argv and argv[0] in ("--version", "-V"):
        print(f"{APP_NAME} {VERSION} (criado pela Teto 💖)")
        return 0
    if argv and argv[0] in ("--help", "-h"):
        print(__doc__)
        return 0
    if argv and argv[0] == "--run-pop-fe":
        return run_pop_fe(argv[1:])
    if argv and argv[0] == "--run-script":
        return run_script(argv[1:])
    if argv and argv[0] == "--wget-shim":
        return wget_shim(argv[1:])
    if argv and argv[0] == "--self-test":
        return self_test(argv[1:])

    root = tk.Tk(className="PS1noPSP")
    PS1noPSPApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
