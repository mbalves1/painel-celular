"""Controle de mídia do PC pelo MPRIS do Linux (playerctl) e volume (pactl).

O app do Spotify, o Chrome/Chromium e o Firefox aparecem como players MPRIS, então
Spotify e YouTube são controlados sem conta de desenvolvedor nem chave de API.
O celular só escolhe uma operação desta lista fixa; nada que ele manda vira comando.
"""
import re
import shutil
import subprocess

TIMEOUT = 3

# operação do celular -> argumentos do playerctl (depois de "-p PLAYER")
OPERACOES_PLAYER = {
    "tocar_pausar": ["play-pause"],
    "proxima": ["next"],
    "anterior": ["previous"],
    "avancar": ["position", "10+"],
    "voltar": ["position", "10-"],
}
OPERACOES_VOLUME = {
    "volume_mais": ["set-sink-volume", "@DEFAULT_SINK@", "+5%"],
    "volume_menos": ["set-sink-volume", "@DEFAULT_SINK@", "-5%"],
    "mudo": ["set-sink-mute", "@DEFAULT_SINK@", "toggle"],
}
OPERACOES_ABRIR = ("abrir_spotify", "abrir_youtube")
OPERACOES = tuple(OPERACOES_PLAYER) + tuple(OPERACOES_VOLUME) + OPERACOES_ABRIR

_FORMATO = "{{status}}\t{{title}}\t{{artist}}\t{{album}}\t{{mpris:artUrl}}\t{{mpris:length}}\t{{position}}"
_NOMES = {"spotify": "Spotify", "chromium": "Chromium", "chrome": "Chrome", "firefox": "Firefox",
          "brave": "Brave", "vivaldi": "Vivaldi", "edge": "Edge", "vlc": "VLC"}


def _rodar(argv):
    r = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT)
    return r.returncode, r.stdout.strip()


def tem_playerctl():
    return shutil.which("playerctl") is not None


def tem_pactl():
    return shutil.which("pactl") is not None


def _nome_amigavel(player):
    base = player.split(".", 1)[0].lower()
    for chave, nome in _NOMES.items():
        if base.startswith(chave):
            return nome
    return player.split(".", 1)[0]


def _microssegundos_para_s(valor):
    try:
        return round(int(float(valor)) / 1_000_000)
    except ValueError:
        return None


def listar_players():
    if not tem_playerctl():
        return []
    codigo, saida = _rodar(["playerctl", "-l"])
    if codigo != 0:
        return []
    return [p for p in saida.splitlines() if p.strip()]


def _ler_player(player):
    codigo, saida = _rodar(["playerctl", "-p", player, "metadata", "--format", _FORMATO])
    if codigo != 0:
        return None
    partes = (saida.split("\t") + [""] * 7)[:7]
    status, titulo, artista, album, capa, duracao, posicao = partes
    # só capa pública (https): um file:// do PC não é servido para o celular
    capa = capa if capa.startswith("https://") else ""
    return {
        "id": player,
        "nome": _nome_amigavel(player),
        "status": status.lower(),          # playing, paused, stopped
        "titulo": titulo,
        "artista": artista,
        "album": album,
        "capa": capa,
        "duracao": _microssegundos_para_s(duracao) if duracao else None,
        "posicao": _microssegundos_para_s(posicao) if posicao else None,
    }


def _ordem(player, preferidos):
    base = player.split(".", 1)[0].lower()
    for i, nome in enumerate(preferidos):
        if base.startswith(nome.lower()):
            return i
    return len(preferidos)


def volume():
    if not tem_pactl():
        return None
    try:
        _, vol = _rodar(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])
        _, mudo = _rodar(["pactl", "get-sink-mute", "@DEFAULT_SINK@"])
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"(\d+)%", vol)
    return {"nivel": int(m.group(1)) if m else None, "mudo": mudo.lower().endswith("yes")}


def estado(preferidos):
    """Players abertos, qual é o ativo e o volume do PC."""
    players = []
    for p in listar_players():
        try:
            info = _ler_player(p)
        except (OSError, subprocess.TimeoutExpired):
            info = None
        if info:
            players.append(info)
    # o ativo: o primeiro tocando; senão, o primeiro pela ordem de preferência do config
    players.sort(key=lambda p: (p["status"] != "playing", _ordem(p["id"], preferidos)))
    return {
        "disponivel": tem_playerctl(),
        "players": players,
        "ativo": players[0]["id"] if players else None,
        "volume": volume(),
    }


def executar(operacao, player, comandos_abrir):
    """Roda uma operação da lista fixa. Devolve (ok, mensagem)."""
    if operacao not in OPERACOES:
        return False, "operação desconhecida"
    if operacao in OPERACOES_PLAYER:
        if not tem_playerctl():
            return False, "playerctl não está instalado"
        if player not in listar_players():
            return False, "player não encontrado"
        codigo, saida = _rodar(["playerctl", "-p", player] + OPERACOES_PLAYER[operacao])
        return codigo == 0, saida or "ok"
    if operacao in OPERACOES_VOLUME:
        if not tem_pactl():
            return False, "pactl não está instalado"
        codigo, saida = _rodar(["pactl"] + OPERACOES_VOLUME[operacao])
        return codigo == 0, saida or "ok"
    argv = comandos_abrir.get(operacao)
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        return False, "comando não configurado"
    if not shutil.which(argv[0]):
        return False, f"{argv[0]} não está instalado"
    subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     stdin=subprocess.DEVNULL, start_new_session=True)
    return True, "aberto"
