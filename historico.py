"""Desempenho ao longo do tempo: amostras de CPU, RAM e temperatura, e os processos
que mais consomem. Tudo lido de /proc e /sys, sem bibliotecas de fora."""
import os
import threading
import time
from collections import deque

INTERVALO = 2              # segundos entre amostras
JANELA = 30 * 60           # 30 minutos
_amostras = deque(maxlen=JANELA // INTERVALO)
_lock = threading.Lock()


def guardar(cpu, ram_pct, temp, agora=None):
    """Chamado pelo monitor de CPU do servidor a cada INTERVALO segundos."""
    with _lock:
        _amostras.append((int(agora if agora is not None else time.time()), cpu, ram_pct, temp))


def serie():
    with _lock:
        dados = list(_amostras)
    return {
        "intervalo": INTERVALO,
        "t": [a[0] for a in dados],
        "cpu": [a[1] for a in dados],
        "ram": [a[2] for a in dados],
        "temp": [a[3] for a in dados],
    }


def ram_pct():
    mem = {}
    with open("/proc/meminfo") as f:
        for linha in f:
            k, v = linha.split(":", 1)
            mem[k] = int(v.split()[0])
    return round(100.0 * (mem["MemTotal"] - mem["MemAvailable"]) / mem["MemTotal"], 1)


# ---------- processos ----------
_PAGINA = os.sysconf("SC_PAGE_SIZE")
_TICKS = os.sysconf("SC_CLK_TCK")
_anterior = {"t": None, "tempos": {}}
_proc_lock = threading.Lock()


def _ler_processos():
    """{pid: (nome, tempo_cpu_em_ticks, ram_em_bytes)} dos processos visíveis."""
    lista = {}
    for nome in os.listdir("/proc"):
        if not nome.isdigit():
            continue
        try:
            with open(f"/proc/{nome}/stat") as f:
                bruto = f.read()
            with open(f"/proc/{nome}/statm") as f:
                rss = int(f.read().split()[1]) * _PAGINA
        except (OSError, ValueError, IndexError):
            continue
        # o nome fica entre parênteses e pode ter espaços; os campos vêm depois do último ")"
        ini, fim = bruto.find("("), bruto.rfind(")")
        campos = bruto[fim + 2:].split()
        try:
            ticks = int(campos[11]) + int(campos[12])  # utime + stime
        except (IndexError, ValueError):
            continue
        lista[int(nome)] = (bruto[ini + 1:fim], ticks, rss)
    return lista


def processos(quantos=5):
    """Os que mais usam CPU desde a última chamada e os que mais usam RAM agora."""
    agora = time.time()
    atuais = _ler_processos()
    with _proc_lock:
        antes_t, antes = _anterior["t"], _anterior["tempos"]
        _anterior["t"], _anterior["tempos"] = agora, {p: v[1] for p, v in atuais.items()}
    nucleos = os.cpu_count() or 1
    cpu = []
    if antes_t is not None and agora > antes_t:
        dt = (agora - antes_t) * _TICKS
        for pid, (nome, ticks, _rss) in atuais.items():
            if pid in antes and ticks >= antes[pid]:
                # porcentagem do PC inteiro, como no cartão de CPU
                cpu.append({"pid": pid, "nome": nome, "cpu": round(100.0 * (ticks - antes[pid]) / dt / nucleos, 1)})
    cpu.sort(key=lambda p: p["cpu"], reverse=True)
    ram = sorted(({"pid": pid, "nome": v[0], "ram_mb": round(v[2] / 1048576)} for pid, v in atuais.items()),
                 key=lambda p: p["ram_mb"], reverse=True)
    return {"cpu": cpu[:quantos], "ram": ram[:quantos], "nucleos": nucleos}
