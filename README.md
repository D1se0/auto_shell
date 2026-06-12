# ⚡ AutoShell

**Automatizador de listener + mejora de TTY + Web Terminal GUI para pentesting ético.**

[![Python](https://img.shields.io/badge/Python-3.8%2B-blue)](https://python.org)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

## 🎯 Descripción

AutoShell automatiza el proceso de recibir una reverse shell, mejora automáticamente la TTY y proporciona una interfaz web con terminal integrada (Local PTY + Reverse Shell) para laboratorios de pentesting ético.

### ✨ Características

- 🚀 **Listener automático** con mejora de TTY integrada (stty, rows/cols, TERM)
- 🖥️ **GUI Web Terminal** con dos pestañas:
  - **Local PTY**: Terminal bash local en el navegador
  - **Reverse Shell**: Terminal para la shell de la víctima
- 📋 **Payload catalog**: 8 payloads predefinidos (Python, Bash, Netcat, Perl, Ruby, PHP)
- 🔐 **Base64 encoding** opcional para evadir filtros
- 📎 **Copia al portapapeles** automática (xclip/xsel)
- 🎨 **Interfaz web moderna** con soporte ANSI colors, historial, debug panel
- 🔄 **Reconexión automática** de WebSockets
- 🛠️ **Comandos rápidos** de enumeración (SUID, cron, sudo, etc.)

## 📦 Requisitos

- Python 3.8+
- Dependencias estándar (sin pip install):
  - `bash`, `stty`, `script` (para mejora TTY)
  - `xclip` o `xsel` (opcional, para portapapeles)
  - Navegador web moderno (Chrome/Firefox)

## 🚀 Uso

```bash
# Básico
python3 auto_shell.py --ip 192.168.1.10 --port 4444

# Con GUI web
python3 auto_shell.py --ip 192.168.1.10 --port 4444 -pt

# Con GUI + puerto web personalizado
python3 auto_shell.py --ip 192.168.1.10 --port 4444 -pt --web-port 8080

# Con payload específico + base64
python3 auto_shell.py --ip 192.168.1.10 --port 4444 -p python3 -ec

# Sin mejora TTY automática (nc clásico)
python3 auto_shell.py --ip 192.168.1.10 --port 4444 --no-auto-tty
```

## Opciones

| Flag | Descripción |
|------|-------------|
| `--ip` | IP del atacante (requerido) |
| `--port` | Puerto de escucha (requerido) |
| `-p, --payload` | Payload: `python3`, `bash`, `nc_e`, `perl`, `ruby`, `php`, etc. |
| `-ec, --encode` | Codificar payload en Base64 |
| `-pt, --page-terminal` | Activar GUI Web Terminal |
| `--web-port` | Puerto web (default: `7777`) |
| `--no-auto-tty` | Desactivar mejora TTY automática |

## 🎨 GUI Web

Al usar `-pt`, se abre automáticamente en `http://127.0.0.1:7777`:

- **Pestaña Local PTY**: Terminal bash en el navegador
- **Pestaña Reverse Shell**: Se activa al recibir la conexión
- **Sidebar**: Comandos rápidos de enumeración + generador de payloads
- **Debug panel**: Monitoreo en tiempo real

## 🔧 Payloads disponibles

| Nombre | Descripción |
|--------|-------------|
| `python3` | Python 3 (socket+subprocess) |
| `bash` | Bash /dev/tcp |
| `bash_196` | Bash variante 196 |
| `nc_e` | Netcat con -e |
| `nc_mkfifo` | Netcat mkfifo |
| `perl` | Perl |
| `ruby` | Ruby |
| `php` | PHP proc_open |

## ⚠️ Advertencia

**USO EXCLUSIVO EN ENTORNOS CONTROLADOS Y CON AUTORIZACIÓN EXPLÍCITA.**

Esta herramienta es solo para laboratorios de pentesting ético, CTFs y entornos de aprendizaje. No usar en sistemas sin autorización.

## 📝 Licencia

MIT © 2026
