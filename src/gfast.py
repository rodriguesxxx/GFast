import os
import json
import re
import shutil
import subprocess
import threading
import time
import datetime
import tkinter as tk
from tkinter import messagebox, ttk
import sys


# ─── Detecção de plataforma e rclone ─────────────────────────────────────────

def _is_windows() -> bool:
    return sys.platform == "win32"

def _app_dir() -> str:
    """Retorna o diretório onde o .exe (PyInstaller) ou o .py está localizado.
    Garante que progresso.json e config.json sejam sempre salvos ao lado do app,
    independente do diretório de trabalho atual (os.getcwd()).
    """
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

def _rclone_bin() -> str:
    if _is_windows():
        if shutil.which("rclone"):
            return "rclone"
        if shutil.which("rclone.exe"):
            return "rclone.exe"
        exe_dir = os.path.dirname(sys.executable)
        local = os.path.join(exe_dir, "rclone.exe")
        if os.path.exists(local):
            return local
        return "rclone.exe"
    return "rclone"

def verificar_rclone() -> bool:
    if _is_windows():
        if shutil.which("rclone") or shutil.which("rclone.exe"):
            return True
        exe_dir = os.path.dirname(sys.executable)
        return os.path.exists(os.path.join(exe_dir, "rclone.exe"))
    return shutil.which("rclone") is not None

def obter_versao_rclone() -> str:
    try:
        out = subprocess.check_output(
            [_rclone_bin(), "version"],
            text=True, encoding="utf-8", errors="replace", timeout=10
        )
        return out.splitlines()[0] if out else "desconhecida"
    except Exception:
        return "erro ao obter versão"


# ─── Arquivos de estado ──────────────────────────────────────────────────────

PROGRESSO_FILE = os.path.join(_app_dir(), "progresso.json")
CONFIG_FILE    = os.path.join(_app_dir(), "config.json")
REMOTE_NAME    = "gdrive_gfast"

# ─── Estado global ───────────────────────────────────────────────────────────

is_paused          = False
is_running         = False
files_copied_count = 0
_copy_process      = None
progress_lock      = threading.Lock()
_console_widget    = None
_MAX_LINES         = 2000
session_start_time = 0
session_accumulated_time = 0
_total_time_base   = 0

_LOG_COLORS = {
    "INFO":  "#8ecae6",
    "OK":    "#52b788",
    "WARN":  "#f4a261",
    "ERROR": "#e63946",
    "SKIP":  "#adb5bd",
    "FIND":  "#b5ead7",
    "COPY":  "#cdb4db",
    "RCLONE":"#e9c46a",
}

# ─── Logger ──────────────────────────────────────────────────────────────────

def log(msg: str, level: str = "INFO"):
    ts   = datetime.datetime.now().strftime("%H:%M:%S")
    tag  = level.upper()
    line = f"[{ts}] [{tag:6s}] {msg}"
    print(line)

    if _console_widget is None:
        return

    def _write():
        w = _console_widget
        w.config(state="normal")
        lines = int(w.index("end-1c").split(".")[0])
        if lines > _MAX_LINES:
            w.delete("1.0", f"{lines - _MAX_LINES}.0")
        w.insert("end", line + "\n", tag)
        w.see("end")
        w.config(state="disabled")

    _console_widget.after(0, _write)


def _console_clear():
    if _console_widget is None:
        return
    _console_widget.config(state="normal")
    _console_widget.delete("1.0", "end")
    _console_widget.config(state="disabled")
    log("Console limpo.", "INFO")


# ─── Aviso rclone ausente ─────────────────────────────────────────────────────

def _aviso_rclone_ausente():
    msg = (
        "rclone não encontrado no PATH.\n\n"
        "Para instalar:\n"
        "  • Windows: https://rclone.org/downloads/  (ou  winget install Rclone.Rclone)\n"
        "Após instalar, reinicie o GFast."
    )
    root.after(0, lambda: messagebox.showerror("rclone não encontrado", msg))
    log("rclone não encontrado no PATH. Veja as instruções na janela de aviso.", "ERROR")


# ─── Autenticação rclone ─────────────────────────────────────────────────────

def _remote_existe() -> bool:
    try:
        out = subprocess.check_output(
            [_rclone_bin(), "listremotes"],
            text=True, encoding="utf-8", errors="replace", timeout=10
        )
        return any(r.strip().rstrip(":") == REMOTE_NAME for r in out.splitlines())
    except Exception:
        return False


def configurar_remote(token_json: str = ""):
    if _remote_existe():
        log(f"Remote '{REMOTE_NAME}' já existe — reutilizando.", "INFO")
        return

    if token_json.strip():
        log(f"Criando remote '{REMOTE_NAME}' com token (sem browser)...", "INFO")

        try:
            parsed = json.loads(token_json.strip())
            token_json_clean = json.dumps(parsed)
        except json.JSONDecodeError as e:
            log(f"Token JSON inválido: {e}", "ERROR")
            raise ValueError(f"Token inválido.\nDetalhe: {e}")

        try:
            config_path = subprocess.check_output(
                [_rclone_bin(), "config", "file"],
                text=True, encoding="utf-8", errors="replace", timeout=10
            ).strip().splitlines()[-1].strip()
        except Exception as e:
            raise RuntimeError(f"Não foi possível localizar rclone.conf: {e}")

        import configparser
        cfg = configparser.RawConfigParser()
        if os.path.exists(config_path):
            cfg.read(config_path, encoding="utf-8")
        if cfg.has_section(REMOTE_NAME):
            cfg.remove_section(REMOTE_NAME)
        cfg.add_section(REMOTE_NAME)
        cfg.set(REMOTE_NAME, "type",          "drive")
        cfg.set(REMOTE_NAME, "scope",         "drive")
        cfg.set(REMOTE_NAME, "token",         token_json_clean)
        cfg.set(REMOTE_NAME, "client_id",     "")
        cfg.set(REMOTE_NAME, "client_secret", "")

        os.makedirs(os.path.dirname(config_path), exist_ok=True)
        with open(config_path, "w", encoding="utf-8") as f:
            cfg.write(f)

        log("Validando e renovando token...", "INFO")
        try:
            result = subprocess.run(
                [_rclone_bin(), "about", f"{REMOTE_NAME}:", "--json"],
                capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=30
            )
            if result.returncode == 0:
                log("Token válido e renovado com sucesso.", "OK")
            else:
                log(f"Aviso na validação do token: {result.stderr.strip()}", "WARN")
        except Exception as e:
            log(f"Não foi possível validar token: {e}", "WARN")

        log(f"Remote '{REMOTE_NAME}' criado com sucesso.", "OK")

    else:
        log("Nenhum token fornecido — abrindo OAuth interativo...", "WARN")
        log("Uma janela do navegador será aberta. Siga as instruções.", "WARN")
        subprocess.run(
            [_rclone_bin(), "config", "create", REMOTE_NAME, "drive", "scope", "drive"],
            check=True,
        )
        log(f"Remote '{REMOTE_NAME}' configurado via OAuth.", "OK")


def _get_remote_token() -> str:
    try:
        out = subprocess.check_output(
            [_rclone_bin(), "config", "dump"],
            text=True, encoding="utf-8", errors="replace", timeout=10
        )
        cfg = json.loads(out)
        remote_cfg = cfg.get(REMOTE_NAME, {})
        token = remote_cfg.get("token", "")
        if not token:
            raise ValueError("Token não encontrado no config do rclone.")
        return token
    except Exception as e:
        log(f"Erro ao ler token do rclone: {e}", "ERROR")
        raise


# ─── Progresso / Config ──────────────────────────────────────────────────────

def _progresso_vazio():
    return {"count": 0, "last_source": "", "last_dest": "", "total_time": 0}

def carregar_progresso():
    if os.path.exists(PROGRESSO_FILE):
        with open(PROGRESSO_FILE, encoding="utf-8") as f:
            data = json.load(f)
        log(f"Progresso carregado: {data.get('count', 0)} arquivo(s) já copiados.", "INFO")
        return data
    return _progresso_vazio()

def salvar_progresso(prog):
    tmp = PROGRESSO_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(prog, f)
    os.replace(tmp, PROGRESSO_FILE)

def salvar_urls(src, dst):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump({"source_folder": src, "destination_folder": dst}, f)

def carregar_urls():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, encoding="utf-8") as f:
            c = json.load(f)
        return c.get("source_folder", ""), c.get("destination_folder", "")
    return "", ""


# ─── Drive helpers ───────────────────────────────────────────────────────────

def extrair_id_drive(url_or_id: str) -> str:
    if url_or_id.startswith("http"):
        parts = url_or_id.split("/")
        if "folders" in parts:
            return parts[-1].split("?")[0]
        if "id=" in url_or_id:
            return url_or_id.split("id=")[-1].split("&")[0]
    return url_or_id


REMOTE_DEST_NAME = f"{REMOTE_NAME}_dest"

# ─── Remote de destino ────────────────────────────────────────────────────────

def _garantir_remote_destino(dest_id: str):
    import configparser

    try:
        out = subprocess.check_output(
            [_rclone_bin(), "config", "dump"],
            text=True, encoding="utf-8", errors="replace", timeout=10
        )
        cfg = json.loads(out)
        dest_cfg = cfg.get(REMOTE_DEST_NAME, {})
        if dest_cfg.get("root_folder_id") == dest_id:
            log(f"Remote destino '{REMOTE_DEST_NAME}' já configurado corretamente.", "INFO")
            return
    except Exception:
        pass

    token = _get_remote_token()

    try:
        config_path = subprocess.check_output(
            [_rclone_bin(), "config", "file"],
            text=True, encoding="utf-8", errors="replace", timeout=10
        ).strip().splitlines()[-1].strip()
    except Exception as e:
        raise RuntimeError(f"Não foi possível localizar rclone.conf: {e}")

    cfg = configparser.RawConfigParser()
    if os.path.exists(config_path):
        cfg.read(config_path, encoding="utf-8")
    if cfg.has_section(REMOTE_DEST_NAME):
        cfg.remove_section(REMOTE_DEST_NAME)
    cfg.add_section(REMOTE_DEST_NAME)
    cfg.set(REMOTE_DEST_NAME, "type",           "drive")
    cfg.set(REMOTE_DEST_NAME, "scope",          "drive")
    cfg.set(REMOTE_DEST_NAME, "root_folder_id", dest_id)
    cfg.set(REMOTE_DEST_NAME, "token",          token)
    cfg.set(REMOTE_DEST_NAME, "client_id",      "")
    cfg.set(REMOTE_DEST_NAME, "client_secret",  "")

    with open(config_path, "w", encoding="utf-8") as f:
        cfg.write(f)

    log(f"Remote destino '{REMOTE_DEST_NAME}' configurado (root={dest_id}).", "OK")


# ─── Cópia via rclone ────────────────────────────────────────────────────────

_RC_UPLOAD_LIMIT   = 7
_RC_API_RATE_LIMIT = 99
_API_RATE_BACKOFF  = 120

def _executar_copia(source_id: str, dest_id: str, transfers: int):
    global files_copied_count, _copy_process, is_paused

    _garantir_remote_destino(dest_id)

    env = os.environ.copy()
    env[f"RCLONE_CONFIG_{REMOTE_NAME.upper()}_ROOT_FOLDER_ID"] = source_id

    cmd = [
        _rclone_bin(), "copy",
        f"{REMOTE_NAME}:",
        f"{REMOTE_DEST_NAME}:",
        "--drive-server-side-across-configs",
        "--fast-list",
        "--drive-list-chunk",  "1000",
        "--checkers",          "32",
        "--transfers",             str(transfers),
        "--drive-chunk-size",      "256M",
        "--drive-use-trash=false",
        "--tpslimit",              "10",
        "--tpslimit-burst",        "12",
        "--drive-pacer-min-sleep", "200ms",
        "--drive-pacer-burst",     "50",
        "--retries",               "10",
        "--retries-sleep",         "30s",
        "--low-level-retries",     "20",
        "--stats",                 "2s",
        "--stats-one-line",
        "--use-json-log",
        "--log-level",             "INFO",
    ]

    log(f"Executando: {' '.join(cmd)}", "RCLONE")
    log("rclone está copiando (server-side) — logs abaixo...", "INFO")
    log("NOTA: a fase de enumeração pode levar alguns minutos...", "INFO")

    _copy_process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        env=env,
    )

    upload_limit_hit   = False
    api_rate_limit_hit = False

    for raw_line in _copy_process.stdout:
        line = raw_line.rstrip()
        if not line:
            continue

        try:
            entry = json.loads(line)
            lvl   = entry.get("level", "info").upper()
            msg   = entry.get("msg", line)

            if "uploadLimitExceeded" in msg or "storageQuota" in msg or \
               "upload limit" in msg.lower():
                upload_limit_hit = True

            if "userRateLimitExceeded" in msg or "User rate limit exceeded" in msg or \
               "rateLimitExceeded" in msg:
                api_rate_limit_hit = True

            _parse_stats_json(entry)

            level_map = {"INFO": "INFO", "WARNING": "WARN", "ERROR": "ERROR", "DEBUG": "SKIP"}
            log(msg, level_map.get(lvl, "RCLONE"))

        except json.JSONDecodeError:
            if "uploadLimitExceeded" in line or "storageQuota" in line or \
               "upload limit" in line.lower():
                upload_limit_hit = True
            if "userRateLimitExceeded" in line or "rateLimitExceeded" in line:
                api_rate_limit_hit = True
            log(line, "RCLONE")

    _copy_process.wait()
    rc = _copy_process.returncode

    if upload_limit_hit:
        return _RC_UPLOAD_LIMIT
    if api_rate_limit_hit and rc != 0:
        return _RC_API_RATE_LIMIT

    return rc


def _parse_stats_json(entry: dict):
    global files_copied_count

    stats = entry.get("stats")
    if isinstance(stats, dict):
        normal      = int(stats.get("transfers",        0))
        server_side = int(stats.get("serverSideCopies", 0))
        done        = max(normal, server_side)
        with progress_lock:
            if done > files_copied_count:
                files_copied_count = done
        ui_atualizar()
        return

    msg = entry.get("msg", "")

    if re.match(r"(?i)cop(ied|y)", msg):
        obj      = entry.get("object", "")
        basename = os.path.basename(obj) if obj else None
        with progress_lock:
            files_copied_count += 1
        ui_atualizar(arquivo_nome=basename)
        return

    m = re.search(r"\(xfr#(\d+)/(\d+)\)", msg)
    if m:
        done = int(m.group(1))
        with progress_lock:
            if done > files_copied_count:
                files_copied_count = done
        ui_atualizar()
        return

    m = re.search(r"Transferred:\s+(\d+)\s*/\s*\d+", msg)
    if m:
        done = int(m.group(1))
        with progress_lock:
            if done > files_copied_count:
                files_copied_count = done
        ui_atualizar()


# ─── UI helpers ──────────────────────────────────────────────────────────────

def formatar_tempo(segundos: int) -> str:
    h, rem = divmod(segundos, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:02d}h {m:02d}m {s:02d}s"
    return f"{m:02d}m {s:02d}s"

def ui_atualizar_tempo_labels():
    session_total = session_accumulated_time
    if is_running and session_start_time > 0:
        session_total += int(time.time() - session_start_time)
    
    total = _total_time_base + session_total
    
    def _update():
        try:
            time_label.config(text=f"Tempo da sessão: {formatar_tempo(session_total)}  |  Tempo total: {formatar_tempo(total)}")
        except NameError:
            pass
    root.after(0, _update)

def _atualizar_tempo_ui():
    if is_running:
        ui_atualizar_tempo_labels()
    root.after(1000, _atualizar_tempo_ui)

def ui_atualizar(arquivo_nome=None):
    def _update():
        files_copied_label.config(text=f"Arquivos copiados nesta sessão: {files_copied_count}")
        if arquivo_nome:
            current_file_label.config(text=f"Último arquivo: {arquivo_nome}")
    root.after(0, _update)

def ui_atualizar_total(total: int):
    def _update():
        files_copied_label.config(
            text=f"Arquivos copiados nesta sessão: {files_copied_count}  |  Total acumulado: {total}"
        )
    root.after(0, _update)

def ui_status(text, fg="#555"):
    root.after(0, lambda: status_label.config(text=text, fg=fg))

def ui_progress_start():
    root.after(0, lambda: progress_bar.start(20))

def ui_progress_stop():
    root.after(0, lambda: progress_bar.stop())


# ─── Orquestrador ────────────────────────────────────────────────────────────

def copy_files(source_url: str, destination_url: str):
    global files_copied_count, is_paused, is_running, session_start_time, session_accumulated_time

    if not verificar_rclone():
        _aviso_rclone_ausente()
        return

    source_id = extrair_id_drive(source_url)
    dest_id   = extrair_id_drive(destination_url)
    log(f"Origem:  {source_id}", "INFO")
    log(f"Destino: {dest_id}",   "INFO")

    token_json = token_entry.get().strip()
    try:
        configurar_remote(token_json)
    except subprocess.CalledProcessError as e:
        log(f"Falha ao configurar remote: {e}", "ERROR")
        ui_progress_stop()
        root.after(0, lambda: messagebox.showerror(
            "Autenticação", f"Falha ao configurar o remote rclone:\n{e}"))
        return

    is_running = True
    session_start_time = time.time()
    progresso = carregar_progresso()
    with progress_lock:
        files_copied_count = 0
    _session_base = progresso.get("count", 0)
    log(f"Arquivos já copiados em sessões anteriores: {_session_base}", "INFO")
    ui_atualizar_total(_session_base)
    ui_progress_start()

    if is_paused:
        ui_progress_stop()
        return

    transfers = max(1, workers_var.get())
    ui_status(f"Copiando com {transfers} transferências paralelas...")

    progresso["last_source"] = source_url
    progresso["last_dest"]   = destination_url
    salvar_progresso(progresso)

    tentativa = 0
    while not is_paused:
        tentativa += 1
        log(f"Iniciando cópia (tentativa #{tentativa})...", "INFO")
        rc = _executar_copia(source_id, dest_id, transfers)

        session_elapsed = int(time.time() - session_start_time)
        session_total = session_accumulated_time + session_elapsed
        progresso["total_time"] = _total_time_base + session_total
        progresso["count"] = _session_base + files_copied_count

        if is_paused:
            is_running = False
            session_accumulated_time += session_elapsed
            session_start_time = 0
            salvar_progresso(progresso)
            ui_atualizar_tempo_labels()
            log(f"Pausado. Total acumulado salvo: {progresso['count']} arquivo(s).", "WARN")
            ui_status("Pausado / interrompido.", "#e65100")
            ui_progress_stop()
            return

        if rc == 0:
            is_running = False
            session_accumulated_time += session_elapsed
            session_start_time = 0
            salvar_progresso(progresso)
            ui_atualizar_tempo_labels()
            ui_atualizar_total(progresso["count"])
            ui_progress_stop()
            log("Operação concluída com sucesso!", "OK")
            ui_status("Concluído! ✓", "#00d4aa")
            root.after(0, lambda: messagebox.showinfo(
                "Concluído", "Todos os arquivos foram copiados com sucesso!"))
            return

        elif rc == _RC_UPLOAD_LIMIT:
            is_running = False
            session_accumulated_time += session_elapsed
            session_start_time = 0
            salvar_progresso(progresso)
            ui_atualizar_tempo_labels()

            agora    = datetime.datetime.now()
            amanha   = (agora + datetime.timedelta(days=1)).replace(
                            hour=0, minute=5, second=0, microsecond=0)
            espera_s = int((amanha - agora).total_seconds())
            log(
                f"⚠ Limite de 750 GB/dia do Google Drive atingido! "
                f"Retomando em {amanha.strftime('%d/%m %H:%M')} "
                f"({espera_s // 3600}h {(espera_s % 3600) // 60}min).",
                "WARN"
            )
            ui_progress_stop()

            fim = time.time() + espera_s
            while time.time() < fim and not is_paused:
                restante = int(fim - time.time())
                h, rem   = divmod(restante, 3600)
                m, s     = divmod(rem, 60)
                ui_status(
                    f"⏸ Limite 750 GB atingido — retomando em {h:02d}:{m:02d}:{s:02d}",
                    "#e65100"
                )
                time.sleep(30)

            if is_paused:
                return

            _session_base = progresso["count"]
            is_running = True
            session_start_time = time.time()
            with progress_lock:
                files_copied_count = 0

            log("Retomando cópia após espera do limite diário...", "INFO")
            ui_status("Retomando...", "#00d4aa")
            ui_progress_start()
            continue

        elif rc == _RC_API_RATE_LIMIT:
            log(
                f"⚠ Rate limit da API do Google Drive. "
                f"Aguardando {_API_RATE_BACKOFF}s antes de retomar...",
                "WARN"
            )
            ui_progress_stop()

            fim = time.time() + _API_RATE_BACKOFF
            while time.time() < fim and not is_paused:
                restante = int(fim - time.time())
                ui_status(f"⏸ Rate limit de API — retomando em {restante}s", "#e65100")
                time.sleep(5)

            if is_paused:
                return

            is_running = True
            session_start_time = time.time()

            log("Retomando após back-off de rate limit...", "INFO")
            ui_status("Retomando...", "#00d4aa")
            ui_progress_start()
            continue

        else:
            log(f"rclone terminou com código {rc}. Verifique o log acima.", "ERROR")
            ui_status(f"rclone encerrou com erro (código {rc}).", "#e63946")
            ui_progress_stop()
            root.after(0, lambda: messagebox.showerror(
                "Erro",
                f"rclone terminou com código de saída {rc}.\nVerifique o console para detalhes."
            ))
            return


# ─── Controles ───────────────────────────────────────────────────────────────

def start_copy_thread():
    threading.Thread(target=_start_copy, daemon=True).start()

def _start_copy():
    global is_paused
    is_paused = False

    src = source_entry.get().strip()
    dst = destination_entry.get().strip()

    if not src or not dst:
        root.after(0, lambda: messagebox.showwarning(
            "Campos vazios", "Insira os links das pastas de origem e destino."))
        return

    salvar_urls(src, dst)
    try:
        copy_files(src, dst)
    except Exception as e:
        log(f"Erro fatal: {e}", "ERROR")
        ui_progress_stop()
        root.after(0, lambda: messagebox.showerror("Erro", str(e)))

def pause_copy():
    global is_paused, _copy_process
    is_paused = True
    if _copy_process and _copy_process.poll() is None:
        _copy_process.terminate()
        log("Processo rclone terminado pelo usuário.", "WARN")
    ui_progress_stop()
    ui_status("Pausado.", "#e65100")
    messagebox.showinfo(
        "Pausa",
        "Cópia interrompida.\n\n"
        "O progresso foi salvo."
    )

def _remover_remote_rclone() -> bool:
    removeu = False
    for nome in (REMOTE_NAME, REMOTE_DEST_NAME):
        try:
            out = subprocess.check_output(
                [_rclone_bin(), "listremotes"],
                text=True, encoding="utf-8", errors="replace", timeout=10
            )
            existe = any(r.strip().rstrip(":") == nome for r in out.splitlines())
            if not existe:
                continue
            subprocess.run(
                [_rclone_bin(), "config", "delete", nome], check=True, timeout=15)
            log(f"Remote '{nome}' removido do rclone config.", "OK")
            removeu = True
        except Exception as e:
            log(f"Não foi possível remover o remote '{nome}': {e}", "ERROR")
    return removeu


def restart_process():
    global is_paused, _copy_process, is_running, session_start_time, session_accumulated_time, _total_time_base
    is_paused = True
    is_running = False
    session_start_time = 0
    session_accumulated_time = 0
    _total_time_base = 0
    if _copy_process and _copy_process.poll() is None:
        _copy_process.terminate()

    if verificar_rclone():
        _remover_remote_rclone()
    else:
        log("rclone não disponível — credenciais locais não removidas.", "WARN")

    for fname in (PROGRESSO_FILE, CONFIG_FILE):
        if os.path.exists(fname):
            os.remove(fname)

    source_entry.delete(0, tk.END)
    destination_entry.delete(0, tk.END)
    token_entry.delete(0, tk.END)
    files_copied_label.config(text="Arquivos copiados nesta sessão: 0  |  Total acumulado: 0")
    time_label.config(text="Tempo da sessão: 00m 00s  |  Tempo total: 00m 00s")
    current_file_label.config(text="Último arquivo: ")
    ui_progress_stop()
    status_label.config(text="", fg="#555")
    _console_clear()
    log("Processo reiniciado. Progresso e credenciais limpos.", "WARN")
    messagebox.showinfo("Reiniciar", "Progresso limpo e credenciais rclone removidas.\nO próximo Iniciar pedirá autenticação novamente.")


# ─── UI ──────────────────────────────────────────────────────────────────────

root = tk.Tk()
root.title("GFast  ⚡  (rclone edition)")
root.geometry("700x880")
root.configure(bg="#1a1a2e")

FONT_LABEL = ("Consolas", 10)
FONT_BTN   = ("Consolas", 11, "bold")
BG         = "#1a1a2e"
BG2        = "#16213e"
ACCENT     = "#0f3460"
FG         = "#e0e0e0"
FG_DIM     = "#888"

style = ttk.Style()
style.theme_use("clam")
style.configure("TProgressbar", troughcolor=ACCENT, background="#00d4aa",
                bordercolor=BG, lightcolor="#00d4aa", darkcolor="#00d4aa")
style.configure("TSeparator", background="#2a2a4a")

def _lbl(parent, text, fg=FG, **kw):
    return tk.Label(parent, text=text, bg=BG, fg=fg, font=FONT_LABEL, **kw)

def _entry(parent, width=46, show=None):
    e = tk.Entry(parent, width=width, font=FONT_LABEL,
                 bg=BG2, fg="#00d4aa", insertbackground="#00d4aa",
                 relief="flat", bd=4)
    if show:
        e.config(show=show)
    return e

def _btn(parent, text, cmd, color="#0f3460", fg=FG):
    return tk.Button(parent, text=text, command=cmd,
                     bg=color, fg=fg, font=FONT_BTN,
                     relief="flat", bd=0, padx=12, pady=6,
                     activebackground="#1a4a80", activeforeground=fg,
                     cursor="hand2")

# ── Cabeçalho ─────────────────────────────────────────────────────────────────

header = tk.Frame(root, bg="#0f3460", pady=8)
header.grid(row=0, column=0, columnspan=2, sticky="ew")
tk.Label(header, text="⚡ GFast  —  Google Drive Copier  [rclone]",
         bg="#0f3460", fg="#00d4aa",
         font=("Consolas", 14, "bold")).pack()

root.columnconfigure(0, weight=0)
root.columnconfigure(1, weight=1)

# ── Status do rclone ──────────────────────────────────────────────────────────

rclone_ok = verificar_rclone()
if rclone_ok:
    versao = obter_versao_rclone()
    rclone_status_text = f"✓ rclone disponível: {versao}"
    rclone_status_fg   = "#52b788"
else:
    rclone_status_text = "✗ rclone NÃO encontrado — instale antes de usar!"
    rclone_status_fg   = "#e63946"

rclone_status_label = tk.Label(root, text=rclone_status_text,
                                bg=BG, fg=rclone_status_fg,
                                font=("Consolas", 9, "bold"))
rclone_status_label.grid(row=1, column=0, columnspan=2, pady=(6, 2))

if not rclone_ok:
    instalar_btn = _btn(root, "Como instalar o rclone", _aviso_rclone_ausente,
                        color="#37474f", fg="#e9c46a")
    instalar_btn.grid(row=2, column=0, columnspan=2, pady=(0, 6))

pad = {"padx": 14, "pady": 4}

saved_source, saved_destination = carregar_urls()

# ── Pastas ────────────────────────────────────────────────────────────────────

_lbl(root, "Pasta origem:").grid(row=3, column=0, sticky="e", **pad)
source_entry = _entry(root)
source_entry.insert(0, saved_source)
source_entry.grid(row=3, column=1, sticky="ew", **pad)

_lbl(root, "Pasta destino:").grid(row=4, column=0, sticky="e", **pad)
destination_entry = _entry(root)
destination_entry.insert(0, saved_destination)
destination_entry.grid(row=4, column=1, sticky="ew", **pad)

ttk.Separator(root, orient="horizontal").grid(
    row=5, column=0, columnspan=2, sticky="ew", padx=14, pady=6)

# ── Token JSON ────────────────────────────────────────────────────────────────

_lbl(root, "Token JSON (opcional):").grid(row=8, column=0, sticky="e", **pad)
token_entry = _entry(root, show="*")
token_entry.grid(row=8, column=1, sticky="ew", **pad)

_token_vis = tk.BooleanVar(value=False)
def _toggle_token():
    if _token_vis.get():
        token_entry.config(show="")
        _toggle_btn.config(text="Ocultar")
    else:
        token_entry.config(show="*")
        _toggle_btn.config(text="Mostrar")
    _token_vis.set(not _token_vis.get())

_toggle_btn = _btn(root, "Mostrar", _toggle_token)
_toggle_btn.grid(row=9, column=1, sticky="w", padx=14)

ttk.Separator(root, orient="horizontal").grid(
    row=10, column=0, columnspan=2, sticky="ew", padx=14, pady=6)

# ── Transferências paralelas ──────────────────────────────────────────────────

_lbl(root, "Transferências paralelas:").grid(row=11, column=0, sticky="e", **pad)
workers_var  = tk.IntVar(value=10)
workers_spin = tk.Spinbox(root, from_=1, to=32, textvariable=workers_var, width=5,
                          font=FONT_LABEL, bg=BG2, fg="#00d4aa",
                          buttonbackground=ACCENT, relief="flat")
workers_spin.grid(row=11, column=1, sticky="w", **pad)
_lbl(root, "(recomendado: 10–15  |  tpslimit: 10 req/s  |  checkers: 32)", fg=FG_DIM).grid(
    row=12, column=0, columnspan=2, pady=(0, 4))

# ── Progresso ─────────────────────────────────────────────────────────────────

progress_bar = ttk.Progressbar(root, length=620, mode="indeterminate", style="TProgressbar")
progress_bar.grid(row=13, column=0, columnspan=2, pady=10, padx=14)

status_label = tk.Label(root, text="", font=("Consolas", 9, "italic"), fg=FG_DIM, bg=BG)
status_label.grid(row=14, column=0, columnspan=2)

_saved_prog  = carregar_progresso()
_saved_total = _saved_prog.get("count", 0)
_total_time_base = _saved_prog.get("total_time", 0)
files_copied_label = tk.Label(
    root,
    text=f"Arquivos copiados nesta sessão: 0  |  Total acumulado: {_saved_total}",
    font=FONT_LABEL, fg=FG, bg=BG
)
files_copied_label.grid(row=15, column=0, columnspan=2)

time_label = tk.Label(
    root,
    text=f"Tempo da sessão: 00m 00s  |  Tempo total: {formatar_tempo(_saved_prog.get('total_time', 0))}",
    font=FONT_LABEL, fg=FG, bg=BG
)
time_label.grid(row=16, column=0, columnspan=2, pady=(0, 4))

current_file_label = tk.Label(root, text="Último arquivo: ", font=("Consolas", 9),
                               fg="#00d4aa", bg=BG, wraplength=640, justify="center")
current_file_label.grid(row=17, column=0, columnspan=2, pady=4)

# ── Botões ────────────────────────────────────────────────────────────────────

btn_frame = tk.Frame(root, bg=BG)
btn_frame.grid(row=18, column=0, columnspan=2, pady=6)

_btn(btn_frame, "▶  Iniciar",   start_copy_thread, color="#00695c").pack(side="left", padx=6)
_btn(btn_frame, "⏸  Pausar",    pause_copy,        color="#e65100").pack(side="left", padx=6)
_btn(btn_frame, "↺  Reiniciar", restart_process,   color="#37474f").pack(side="left", padx=6)

# ── Console ───────────────────────────────────────────────────────────────────

console_frame = tk.Frame(root, bg=BG, bd=0)
console_frame.grid(row=19, column=0, columnspan=2, sticky="nsew", padx=14, pady=(6, 10))
root.rowconfigure(19, weight=1)

console_header = tk.Frame(console_frame, bg="#0a0a1a")
console_header.pack(fill="x")
tk.Label(console_header, text="● CONSOLE  (rclone output)", bg="#0a0a1a", fg="#00d4aa",
         font=("Consolas", 9, "bold"), pady=3).pack(side="left", padx=8)
_btn(console_header, "limpar", _console_clear, color="#0a0a1a", fg=FG_DIM).pack(side="right", padx=4)

console_text = tk.Text(
    console_frame,
    bg="#0a0a1a", fg=FG,
    font=("Consolas", 9),
    relief="flat", bd=0,
    state="disabled",
    wrap="word",
    height=14,
    selectbackground="#1e3a5f",
)
console_scroll = tk.Scrollbar(console_frame, command=console_text.yview,
                               bg=BG2, troughcolor="#0a0a1a", relief="flat")
console_text.configure(yscrollcommand=console_scroll.set)
console_scroll.pack(side="right", fill="y")
console_text.pack(side="left", fill="both", expand=True)

for tag, color in _LOG_COLORS.items():
    console_text.tag_configure(tag, foreground=color)

_console_widget = console_text

source_entry.bind("<FocusOut>",
    lambda e: salvar_urls(source_entry.get(), destination_entry.get()))
destination_entry.bind("<FocusOut>",
    lambda e: salvar_urls(source_entry.get(), destination_entry.get()))

if rclone_ok:
    log(f"GFast iniciado. {obter_versao_rclone()}", "OK")
    log(f"Dados salvos em: {_app_dir()}", "INFO")
    if _saved_total > 0:
        log(f"Progresso anterior detectado: {_saved_total} arquivo(s) já copiados.", "INFO")
    if _remote_existe():
        log(f"Remote '{REMOTE_NAME}' já configurado — pronto para copiar.", "OK")
    else:
        log(f"Remote '{REMOTE_NAME}' não encontrado — será criado ao iniciar.", "WARN")
else:
    log("ATENÇÃO: rclone não encontrado no PATH. Instale-o antes de continuar.", "ERROR")

root.after(1000, _atualizar_tempo_ui)
root.mainloop()