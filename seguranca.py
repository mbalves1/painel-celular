"""Celular confiado: pareamento, chaves e registro de eventos.

Como funciona:
  1. O celular pede um pareamento (POST /api/parear). O servidor sorteia um código
     de 6 dígitos, grava o pedido em `pareamento_pendente.json` e avisa no PC.
  2. No PC, você confirma com `python3 server.py --confiar CODIGO`. A confirmação
     é feita no terminal, e não numa página, porque com o cabo (adb reverse) o
     celular também chega pelo 127.0.0.1 e poderia confirmar a si mesmo.
  3. O celular pergunta se já foi confirmado (POST /api/parear/concluir). Quando foi,
     o servidor gera uma chave aleatória, guarda só o hash dela em `aparelhos.json`
     e entrega a chave ao celular num cookie HttpOnly.

Só existe um pedido pendente por vez: um pedido novo substitui o anterior.
"""
import hashlib
import hmac
import json
import os
import secrets
import shutil
import subprocess
import threading
import time
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
APARELHOS_PATH = os.path.join(BASE, "aparelhos.json")
PENDENTE_PATH = os.path.join(BASE, "pareamento_pendente.json")
LOG_PATH = os.path.join(BASE, "execucoes.log")

COOKIE = "painel_chave"
VALIDADE_CODIGO = 120          # segundos
VALIDADE_COOKIE = 365 * 86400  # segundos

_lock = threading.Lock()


# ---------- arquivos ----------
def _ler_json(caminho, padrao):
    try:
        with open(caminho, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return padrao


def _gravar_json(caminho, dados):
    """Grava de uma vez (arquivo temporário + rename) e só o seu usuário lê."""
    tmp = caminho + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, caminho)


def _apagar(caminho):
    try:
        os.remove(caminho)
    except FileNotFoundError:
        pass


def _hash(texto):
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


# ---------- registro ----------
def registrar(evento, **dados):
    """Acrescenta uma linha em execucoes.log: data, evento e detalhes."""
    partes = [datetime.now().astimezone().isoformat(timespec="seconds"), evento]
    partes += [f"{k}={v}" for k, v in dados.items()]
    try:
        fd = os.open(LOG_PATH, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            # nada do que o celular manda pode quebrar a linha do registro
            f.write(" | ".join(str(p).replace("\n", " ").replace("\r", " ") for p in partes) + "\n")
    except OSError:
        pass


def _avisar_no_pc(titulo, texto):
    print(f"{titulo}: {texto}", flush=True)
    if shutil.which("notify-send"):
        try:
            subprocess.Popen(["notify-send", "-a", "Painel", titulo, texto],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass


# ---------- pareamento (lado do servidor) ----------
def pedir_pareamento(ip, user_agent, agora=None):
    """Cria um pedido novo, substituindo qualquer pedido anterior."""
    agora = time.time() if agora is None else agora
    pedido = {
        "pedido": secrets.token_urlsafe(16),
        "codigo_hash": None,
        "expira": agora + VALIDADE_CODIGO,
        "ip": ip,
        "aparelho": (user_agent or "")[:120],
        "confirmado": False,
        "nome": None,
    }
    codigo = f"{secrets.randbelow(1_000_000):06d}"
    pedido["codigo_hash"] = _hash(codigo)
    with _lock:
        _gravar_json(PENDENTE_PATH, pedido)
    registrar("pareamento_pedido", ip=ip)
    _avisar_no_pc("Painel: celular quer ser confiado",
                  f"código {codigo} (de {ip}). Para aceitar: python3 server.py --confiar {codigo}")
    return {"pedido": pedido["pedido"], "codigo": codigo, "expira_em": VALIDADE_CODIGO}


def concluir_pareamento(pedido_id, agora=None):
    """Devolve (estado, chave). estado: 'pendente', 'confiado' ou 'expirado'."""
    agora = time.time() if agora is None else agora
    with _lock:
        pedido = _ler_json(PENDENTE_PATH, None)
        if not pedido or not hmac.compare_digest(str(pedido.get("pedido", "")), str(pedido_id or "")):
            return "expirado", None
        if not pedido.get("confirmado"):
            if agora > pedido.get("expira", 0):
                _apagar(PENDENTE_PATH)
                return "expirado", None
            return "pendente", None
        chave = secrets.token_urlsafe(32)
        aparelhos = _ler_json(APARELHOS_PATH, [])
        aparelhos.append({
            "nome": pedido.get("nome") or _nome_livre(aparelhos),
            "chave_hash": _hash(chave),
            "desde": datetime.fromtimestamp(agora).astimezone().isoformat(timespec="seconds"),
            "aparelho": pedido.get("aparelho", ""),
        })
        _gravar_json(APARELHOS_PATH, aparelhos)
        _apagar(PENDENTE_PATH)
    registrar("pareamento_concluido", nome=aparelhos[-1]["nome"], ip=pedido.get("ip"))
    return "confiado", chave


def chave_valida(chave):
    if not chave:
        return False
    alvo = _hash(chave)
    return any(hmac.compare_digest(a.get("chave_hash", ""), alvo)
               for a in _ler_json(APARELHOS_PATH, []))


def chave_do_cookie(cabecalho_cookie):
    for parte in (cabecalho_cookie or "").split(";"):
        nome, _, valor = parte.strip().partition("=")
        if nome == COOKIE:
            return valor
    return None


def cookie_da_chave(chave):
    return f"{COOKIE}={chave}; Max-Age={VALIDADE_COOKIE}; Path=/; HttpOnly; SameSite=Strict"


def origem_permitida(origin, host):
    """Sem Origin (navegadores antigos) passa; com Origin, tem que ser o próprio painel."""
    if not origin:
        return True
    return origin in (f"http://{host}", f"https://{host}")


# ---------- linha de comando (lado do PC) ----------
def _nome_livre(aparelhos):
    usados = {a.get("nome") for a in aparelhos}
    n = 1
    while f"celular-{n}" in usados:
        n += 1
    return f"celular-{n}"


def confiar(codigo, nome=None, agora=None):
    """Confirma o código mostrado no celular. Devolve uma mensagem para o terminal."""
    agora = time.time() if agora is None else agora
    codigo = (codigo or "").strip().replace(" ", "")
    with _lock:
        pedido = _ler_json(PENDENTE_PATH, None)
        if not pedido or agora > pedido.get("expira", 0):
            return False, "Nenhum pedido pendente, ou o código expirou. Peça um código novo no celular."
        if not hmac.compare_digest(pedido.get("codigo_hash", ""), _hash(codigo)):
            return False, "O código não confere com o que está no celular."
        if nome and any(a.get("nome") == nome for a in _ler_json(APARELHOS_PATH, [])):
            return False, f"Já existe um celular chamado {nome}. Escolha outro nome."
        pedido["confirmado"] = True
        pedido["nome"] = nome
        _gravar_json(PENDENTE_PATH, pedido)
    registrar("pareamento_confirmado_no_pc", ip=pedido.get("ip"))
    return True, "Confirmado. O celular termina o pareamento sozinho em alguns segundos."


def listar_aparelhos():
    return [{k: a.get(k) for k in ("nome", "desde", "aparelho")} for a in _ler_json(APARELHOS_PATH, [])]


def esquecer(nome):
    with _lock:
        aparelhos = _ler_json(APARELHOS_PATH, [])
        restantes = [a for a in aparelhos if a.get("nome") != nome]
        if len(restantes) == len(aparelhos):
            return False
        _gravar_json(APARELHOS_PATH, restantes)
    registrar("aparelho_esquecido", nome=nome)
    return True
