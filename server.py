#!/usr/bin/env python3
"""Servidor do painel para celular antigo.

Serve a página em static/ e quatro APIs em JSON:
  /api/stats    CPU, RAM, disco, temperatura e uptime deste PC
  /api/clima    tempo atual e previsão (Open-Meteo, sem chave)
  /api/agenda   próximos eventos (links iCal secretos do Google Agenda)
  /api/emails   e-mails não lidos (IMAP do Gmail com senha de app)
  /api/stats/historico   CPU, RAM e temperatura dos últimos 30 minutos
  /api/processos         os processos que mais usam CPU e RAM
  /api/midia             players abertos (Spotify, YouTube no navegador) e volume
  POST /api/midia/{op}   tocar/pausar, pular, volume, abrir; só celular confiado

e as rotas do celular confiado (veja seguranca.py):
  GET  /api/parear/estado     este celular já é confiado?
  POST /api/parear            pede um código de pareamento
  POST /api/parear/concluir   recebe a chave depois da confirmação no PC

Linha de comando:
  python3 server.py --confiar CODIGO [--nome NOME]   aceita o celular que mostra CODIGO
  python3 server.py --aparelhos                      lista os celulares confiados
  python3 server.py --esquecer NOME                  tira a confiança de um celular
"""
import argparse
import email
import email.header
import email.utils
import imaplib
import json
import os
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import historico
import midia
import seguranca

BASE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(BASE, "static")
CONFIG_PATH = os.path.join(BASE, "config.json")


def carregar_config():
    cfg = {
        "porta": 8765,
        "cidade": "São Paulo",
        "latitude": None,
        "longitude": None,
        "ical_urls": [],
        "gmail_usuario": "",
        "gmail_senha_app": "",
        # 0.0.0.0 aceita o celular pelo Wi-Fi; 127.0.0.1 aceita só o cabo (adb reverse)
        "escutar_em": "0.0.0.0",
        # controles arriscados: cada um fica desligado até você ligar aqui
        "permitir": {"desligar_pc": False, "reiniciar_pc": False, "suspender_pc": False},
        # aba Mídia: ordem de preferência dos players e os dois comandos de abrir
        "midia": {
            "players": ["spotify", "chromium", "chrome", "firefox"],
            "abrir_spotify": ["spotify"],
            "abrir_youtube": ["xdg-open", "https://www.youtube.com"],
        },
    }
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, encoding="utf-8") as f:
            lido = json.load(f)
        permitir = dict(cfg["permitir"])
        permitir.update({k: v is True for k, v in (lido.pop("permitir", None) or {}).items()})
        midia_cfg = dict(cfg["midia"])
        midia_cfg.update(lido.pop("midia", None) or {})
        cfg.update(lido)
        cfg["permitir"] = permitir
        cfg["midia"] = midia_cfg
    return cfg


CFG = carregar_config()


# ---------- cache simples ----------
_cache = {}
_cache_lock = threading.Lock()


def em_cache(chave, segundos, func):
    """Guarda o resultado por `segundos`. Em erro, reaproveita o último valor bom
    e tenta de novo em 30 s."""
    agora = time.time()
    with _cache_lock:
        item = _cache.get(chave)
    if item and agora < item[0]:
        return item[1]
    try:
        valor, validade = func(), segundos
    except Exception as e:
        valor = item[1] if item else {"erro": str(e)}
        validade = 30
    with _cache_lock:
        _cache[chave] = (agora + validade, valor)
    return valor


def baixar_json(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": "painel-celular/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


# ---------- status do PC ----------
_cpu = {"pct": 0.0}


def _ler_cpu():
    with open("/proc/stat") as f:
        partes = [int(x) for x in f.readline().split()[1:]]
    ocioso = partes[3] + partes[4]
    return ocioso, sum(partes)


def _monitor_cpu():
    o1, t1 = _ler_cpu()
    while True:
        time.sleep(2)
        o2, t2 = _ler_cpu()
        dt = t2 - t1
        if dt > 0:
            _cpu["pct"] = round(100.0 * (1 - (o2 - o1) / dt), 1)
        o1, t1 = o2, t2
        try:
            historico.guardar(_cpu["pct"], historico.ram_pct(), _temperatura())
        except (OSError, KeyError, ZeroDivisionError):
            pass


def _temperatura():
    base = "/sys/class/hwmon"
    try:
        for d in sorted(os.listdir(base)):
            caminho = os.path.join(base, d)
            with open(os.path.join(caminho, "name")) as f:
                nome = f.read().strip()
            if nome in ("coretemp", "k10temp", "zenpower"):
                with open(os.path.join(caminho, "temp1_input")) as f:
                    return round(int(f.read()) / 1000)
    except OSError:
        pass
    return None


def stats():
    mem = {}
    with open("/proc/meminfo") as f:
        for linha in f:
            k, v = linha.split(":", 1)
            mem[k] = int(v.split()[0])  # kB
    ram_total = mem["MemTotal"] / 1048576
    ram_usada = (mem["MemTotal"] - mem["MemAvailable"]) / 1048576
    disco = shutil.disk_usage("/")
    with open("/proc/uptime") as f:
        uptime = int(float(f.read().split()[0]))
    return {
        "host": socket.gethostname(),
        "cpu": _cpu["pct"],
        "nucleos": os.cpu_count(),
        "carga": round(os.getloadavg()[0], 2),
        "ram_usada": round(ram_usada, 1),
        "ram_total": round(ram_total, 1),
        "disco_usado": round(disco.used / 1e9),
        "disco_total": round(disco.total / 1e9),
        "temp": _temperatura(),
        "uptime": uptime,
    }


# ---------- clima ----------
def _coordenadas():
    if CFG.get("latitude") is not None and CFG.get("longitude") is not None:
        return CFG["latitude"], CFG["longitude"], CFG.get("cidade", "")
    q = urllib.parse.urlencode({"name": CFG["cidade"], "count": 1, "language": "pt"})
    r = baixar_json("https://geocoding-api.open-meteo.com/v1/search?" + q)
    if not r.get("results"):
        raise ValueError("cidade não encontrada: " + CFG["cidade"])
    p = r["results"][0]
    return p["latitude"], p["longitude"], p["name"]


def clima():
    geo = em_cache("geo", 86400, lambda: dict(zip(("lat", "lon", "nome"), _coordenadas())))
    if "erro" in geo:
        raise ValueError(geo["erro"])
    lat, lon, nome = geo["lat"], geo["lon"], geo["nome"]
    q = urllib.parse.urlencode({
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,is_day",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": "auto",
        "forecast_days": 4,
    })
    r = baixar_json("https://api.open-meteo.com/v1/forecast?" + q)
    c, d = r["current"], r["daily"]
    return {
        "cidade": nome,
        "temp": round(c["temperature_2m"]),
        "sensacao": round(c["apparent_temperature"]),
        "umidade": c["relative_humidity_2m"],
        "vento": round(c["wind_speed_10m"]),
        "codigo": c["weather_code"],
        "dia": c["is_day"],
        "previsao": [
            {
                "data": d["time"][i],
                "codigo": d["weather_code"][i],
                "max": round(d["temperature_2m_max"][i]),
                "min": round(d["temperature_2m_min"][i]),
                "chuva": d["precipitation_probability_max"][i],
            }
            for i in range(len(d["time"]))
        ],
    }


# ---------- agenda ----------
def agenda():
    urls = CFG.get("ical_urls") or []
    if not urls:
        return {"configurado": False}
    try:
        import icalendar
        import recurring_ical_events
    except ImportError:
        return {"configurado": False, "erro": "instale icalendar e recurring_ical_events"}

    agora = datetime.now().astimezone()
    fim = agora + timedelta(days=7)
    eventos = []
    for url in urls:
        req = urllib.request.Request(url, headers={"User-Agent": "painel-celular/1.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            cal = icalendar.Calendar.from_ical(r.read())
        for ev in recurring_ical_events.of(cal).between(agora - timedelta(hours=12), fim):
            ini = ev.get("DTSTART").dt
            fim_ev = ev.get("DTEND").dt if ev.get("DTEND") else ini
            dia_inteiro = not isinstance(ini, datetime)
            if dia_inteiro:
                ini_dt = datetime.combine(ini, datetime.min.time()).astimezone()
                fim_dt = datetime.combine(fim_ev, datetime.min.time()).astimezone()
            else:
                ini_dt = ini.astimezone()
                fim_dt = fim_ev.astimezone() if isinstance(fim_ev, datetime) else ini_dt
            if fim_dt < agora:
                continue
            eventos.append({
                "titulo": str(ev.get("SUMMARY", "(sem título)")),
                "inicio": ini_dt.isoformat(),
                "dia_inteiro": dia_inteiro,
                "_ord": ini_dt.timestamp(),
            })
    eventos.sort(key=lambda e: e["_ord"])
    for e in eventos:
        del e["_ord"]
    return {"configurado": True, "eventos": eventos[:8]}


# ---------- e-mails ----------
def _decodificar(valor):
    partes = []
    for texto, cod in email.header.decode_header(valor or ""):
        if isinstance(texto, bytes):
            texto = texto.decode(cod or "utf-8", errors="replace")
        partes.append(texto)
    return "".join(partes).strip()


def emails():
    usuario, senha = CFG.get("gmail_usuario"), CFG.get("gmail_senha_app")
    if not usuario or not senha:
        return {"configurado": False}
    m = imaplib.IMAP4_SSL("imap.gmail.com", timeout=15)
    try:
        m.login(usuario, senha.replace(" ", ""))
        m.select("INBOX", readonly=True)
        _, dados = m.search(None, "UNSEEN")
        ids = dados[0].split()
        lista = []
        for i in reversed(ids[-15:]):
            _, msg = m.fetch(i, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
            cab = email.message_from_bytes(msg[0][1])
            remetente = _decodificar(cab.get("From"))
            nome, _addr = email.utils.parseaddr(remetente)
            try:
                quando = email.utils.parsedate_to_datetime(cab.get("Date")).astimezone().isoformat()
            except (TypeError, ValueError):
                quando = None
            lista.append({
                "de": nome or _addr,
                "assunto": _decodificar(cab.get("Subject")) or "(sem assunto)",
                "data": quando,
            })
        return {"configurado": True, "nao_lidos": len(ids), "mensagens": lista}
    finally:
        try:
            m.logout()
        except Exception:
            pass


def limpar_cache():
    """Apaga os dados guardados (menos a localização da cidade) para buscar tudo de novo."""
    with _cache_lock:
        for chave in [k for k in _cache if k != "geo"]:
            del _cache[chave]
    return {"ok": True}


# ---------- HTTP ----------
ROTAS = {
    "/api/stats": lambda: stats(),
    "/api/clima": lambda: em_cache("clima", 600, clima),
    "/api/agenda": lambda: em_cache("agenda", 300, agenda),
    "/api/emails": lambda: em_cache("emails", 50, emails),
    "/api/stats/historico": lambda: historico.serie(),
    "/api/processos": lambda: em_cache("processos", 4, historico.processos),
    "/api/midia": lambda: em_cache("midia", 1, lambda: midia.estado(CFG["midia"].get("players") or [])),
    "/api/atualizar": lambda: limpar_cache(),
    "/api/versao": lambda: {"versao": int(os.path.getmtime(os.path.join(STATIC, "index.html")))},
}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=STATIC, **kw)

    # ---------- celular confiado ----------
    def celular_confiado(self):
        """Use em toda rota que age no PC (fases 2 e 3)."""
        return seguranca.chave_valida(seguranca.chave_do_cookie(self.headers.get("Cookie")))

    def _responder(self, status, dados, cabecalhos=()):
        corpo = json.dumps(dados, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        for nome, valor in cabecalhos:
            self.send_header(nome, valor)
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def _ler_corpo_json(self):
        tamanho = int(self.headers.get("Content-Length") or 0)
        if tamanho > 4096:
            raise ValueError("corpo grande demais")
        bruto = self.rfile.read(tamanho) if tamanho else b"{}"
        dados = json.loads(bruto.decode("utf-8") or "{}")
        if not isinstance(dados, dict):
            raise ValueError("corpo inválido")
        return dados

    def do_POST(self):
        caminho = self.path.split("?", 1)[0]
        # Só JSON e só da própria página: um formulário de outro site não consegue
        # mandar application/json sem a permissão do servidor (CORS), e o Origin,
        # quando o navegador manda, tem que ser o do painel.
        tipo = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if tipo != "application/json" or not seguranca.origem_permitida(
                self.headers.get("Origin"), self.headers.get("Host")):
            self._responder(403, {"erro": "pedido recusado"})
            return
        try:
            dados = self._ler_corpo_json()
        except (ValueError, UnicodeDecodeError):
            self._responder(400, {"erro": "corpo inválido"})
            return

        if caminho == "/api/parear":
            r = seguranca.pedir_pareamento(self.client_address[0], self.headers.get("User-Agent"))
            self._responder(200, r)
        elif caminho.startswith("/api/midia/"):
            operacao = caminho[len("/api/midia/"):]
            if not self.celular_confiado():
                self._responder(403, {"erro": "celular não confiado"})
                return
            if operacao not in midia.OPERACOES:
                self._responder(404, {"erro": "operação desconhecida"})
                return
            try:
                ok, msg = midia.executar(operacao, str(dados.get("player") or ""), CFG["midia"])
            except (OSError, subprocess.TimeoutExpired) as e:
                ok, msg = False, str(e)
            seguranca.registrar("midia", operacao=operacao, player=dados.get("player") or "-",
                                ip=self.client_address[0], resultado="ok" if ok else msg)
            with _cache_lock:
                _cache.pop("midia", None)
            self._responder(200 if ok else 409, {"ok": ok, "mensagem": msg})
        elif caminho == "/api/parear/concluir":
            estado, chave = seguranca.concluir_pareamento(dados.get("pedido"))
            if estado == "confiado":
                self._responder(200, {"estado": estado},
                                [("Set-Cookie", seguranca.cookie_da_chave(chave))])
            else:
                self._responder(410 if estado == "expirado" else 200, {"estado": estado})
        else:
            self._responder(404, {"erro": "rota não encontrada"})

    def do_GET(self):
        caminho = self.path.split("?", 1)[0]
        if caminho == "/api/parear/estado":
            self._responder(200, {"confiado": self.celular_confiado()})
            return
        if caminho in ("/", "/index.html"):
            print("página aberta por", self.client_address[0], "|", self.headers.get("User-Agent"), flush=True)
        if caminho in ROTAS:
            try:
                corpo = json.dumps(ROTAS[caminho](), ensure_ascii=False).encode("utf-8")
                self.send_response(200)
            except Exception as e:
                corpo = json.dumps({"erro": str(e)}).encode("utf-8")
                self.send_response(500)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)
            return
        super().do_GET()

    def end_headers(self):
        # página e arquivos sempre novos: o navegador não guarda versão antiga
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        super().end_headers()

    def log_message(self, fmt, *args):
        pass  # silencioso


def linha_de_comando(argv=None):
    """Trata --confiar, --aparelhos e --esquecer. Devolve o código de saída, ou None
    quando não há comando e o servidor deve subir."""
    p = argparse.ArgumentParser(description="Servidor do painel no celular")
    p.add_argument("--confiar", metavar="CODIGO", help="aceita o celular que mostra este código")
    p.add_argument("--nome", help="nome do celular, usado com --confiar")
    p.add_argument("--aparelhos", action="store_true", help="lista os celulares confiados")
    p.add_argument("--esquecer", metavar="NOME", help="tira a confiança de um celular")
    a = p.parse_args(argv)
    if a.confiar:
        ok, msg = seguranca.confiar(a.confiar, a.nome)
        print(msg)
        return 0 if ok else 1
    if a.aparelhos:
        lista = seguranca.listar_aparelhos()
        if not lista:
            print("Nenhum celular confiado.")
        for ap in lista:
            print(f"{ap['nome']}  (desde {ap['desde']})  {ap['aparelho']}")
        return 0
    if a.esquecer:
        if seguranca.esquecer(a.esquecer):
            print(f"{a.esquecer} não é mais confiado.")
            return 0
        print(f"Nenhum celular chamado {a.esquecer}. Veja os nomes com --aparelhos.")
        return 1
    return None


if __name__ == "__main__":
    codigo = linha_de_comando()
    if codigo is not None:
        raise SystemExit(codigo)
    threading.Thread(target=_monitor_cpu, daemon=True).start()
    porta = int(CFG["porta"])
    srv = ThreadingHTTPServer((CFG["escutar_em"], porta), Handler)
    print(f"Painel em http://localhost:{porta}, escutando em {CFG['escutar_em']}  (Ctrl+C para parar)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
