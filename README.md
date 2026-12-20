# Painel no celular antigo

Uma página em tela cheia com relógio, clima, status do PC, agenda e e-mails não lidos.
O servidor roda no computador e o celular só abre a página.

## Rodar

### Primeira vez

```bash
./iniciar.sh
```

O script cria o ambiente Python na primeira vez e sobe o servidor na porta 8765.
Se o celular estiver no `adb`, ele também cria o túnel USB (`adb reverse`), mantém a tela
ligada enquanto o celular carrega e abre a página no navegador do celular.

### Por que o terminal só diz que executou

O servidor roda em segundo plano, como um serviço do Linux (systemd), e não preso ao terminal como um
`npm run dev`. Por isso o `systemctl --user start` volta na hora: ele só pede para o serviço subir e não mostra
a saída. O servidor continua rodando depois que você fecha o terminal e sobe sozinho quando você entra no
computador. O `./iniciar.sh` faz o mesmo: sobe o servidor em segundo plano, se ele ainda não estiver no ar.

Para ver o que ele está fazendo, use o `status` ou o `journalctl` abaixo.

### Comandos do dia a dia

```bash
systemctl --user start painel-celular      # iniciar
systemctl --user stop painel-celular       # parar
systemctl --user restart painel-celular    # reiniciar (depois de atualizar ou mudar o config.json)
systemctl --user status painel-celular     # ver se está rodando e as últimas linhas da saída
journalctl --user -u painel-celular -f     # acompanhar a saída ao vivo; Ctrl+C sai só da visualização
```

No `status`, a linha `Active: active (running)` quer dizer que está no ar.

### Atualizar depois de um merge

Na pasta do painel:

```bash
git pull
systemctl --user restart painel-celular
```

Se a fase nova pede algum programa (a aba Mídia pede o `playerctl`), instale antes de reiniciar.
O celular recarrega a página sozinho em até 30 segundos quando ela muda no computador.

### Ver rodando no terminal, como num projeto Node

Pare o serviço antes, para liberar a porta 8765, e rode o servidor em primeiro plano:

```bash
systemctl --user stop painel-celular
.venv/bin/python server.py                 # a saída aparece aqui; Ctrl+C para
systemctl --user start painel-celular      # volta a rodar em segundo plano
```

Use o Python do `.venv` (criado pelo `./iniciar.sh`), que tem as bibliotecas da agenda.

## Conectar o celular

1. `sudo apt install adb`
2. No celular: Configurações → Sobre o telefone → toque 7× em **Número da versão**.
3. Opções do desenvolvedor → ative **Depuração USB**.
4. Use um cabo que transfira dados e aceite o aviso "Permitir depuração USB".
5. `adb devices` deve listar o aparelho.

Sem cabo de dados, também dá pelo Wi-Fi: abra `http://IP-DO-PC:8765` no celular
(o `iniciar.sh` mostra o IP). Nesse caso, a porta 8765 precisa estar liberada no firewall.

No celular, toque uma vez na tela para entrar em tela cheia. Se o navegador oferecer
**Adicionar à tela inicial**, use: o atalho abre a página sem barra de endereço.

## Configurar (`config.json`)

O arquivo `config.example.json` mostra todos os campos.

- **cidade**: nome da cidade para o clima. Se preferir, informe `latitude` e `longitude`.
- **ical_urls**: Google Agenda → ⚙ Configurações → clique na agenda → *Integrar agenda* →
  copie o **Endereço secreto no formato iCal**. Aceita vários links.
- **gmail_usuario** / **gmail_senha_app**: crie uma senha de app em
  <https://myaccount.google.com/apppasswords> (exige verificação em duas etapas).
  Não use a sua senha normal. O painel só lê os e-mails: abre a caixa em modo leitura e não marca nada como lido.

`config.json` contém senhas, então ele está no `.gitignore` e só o seu usuário pode lê-lo.
Depois de editar, reinicie o servidor.

## Abas

A barra embaixo troca entre quatro telas, e o celular volta na última aberta:

- **Painel:** relógio, clima, status do PC, agenda e e-mails, como antes.
- **E-mails:** até 15 não lidos em tela cheia, com a hora. Só leitura, nada é marcado como lido.
- **Desempenho:** gráficos de CPU, RAM e temperatura dos últimos 30 minutos (amostra a cada 2 s, guardada só na
  memória do servidor) e os 5 processos que mais usam CPU e RAM.
- **Mídia:** o que está tocando no Spotify ou no YouTube do PC, com tocar/pausar, anterior, próxima, voltar e
  avançar 10 s, volume, mudo e botões para abrir o Spotify ou o YouTube. Com mais de um player aberto, escolha qual
  controlar. Os botões só funcionam num [celular confiado](#celular-confiado).

### Mídia: o que o PC precisa

```bash
sudo apt install playerctl
```

O `playerctl` usa o MPRIS, o padrão do Linux que o app do Spotify, o Chrome/Chromium e o Firefox já seguem, então não
precisa de conta de desenvolvedor nem chave do Spotify. O volume usa o `pactl`, que vem com o PulseAudio e com o
PipeWire (`pipewire-pulse`). A capa só aparece quando o player informa um endereço `https` (o Spotify informa).

No `config.json`, a seção `midia` define a ordem de preferência dos players e o comando de cada botão Abrir:

```json
"midia": {
  "players": ["spotify", "chromium", "chrome", "firefox"],
  "abrir_spotify": ["spotify"],
  "abrir_youtube": ["xdg-open", "https://www.youtube.com"]
}
```

O celular só escolhe uma operação de uma lista fixa (`midia.py`); nada que ele manda vira comando. Cada toque fica
registrado em `execucoes.log`.

## Celular confiado

As próximas abas (Mídia e Comandos) vão agir no computador, então só um celular confiado poderá usá-las.
Você confia no celular uma vez e depois não digita mais nada.

1. No celular, toque em **Confiar neste celular**, ao lado de Recarregar. Ele mostra um código de 6 dígitos.
2. No computador, na pasta do painel, rode o comando que aparece na tela:

   ```bash
   python3 server.py --confiar 123456 --nome sala   # --nome é opcional
   ```

3. Em alguns segundos o celular mostra que agora é confiado e o botão some.

O código vale 2 minutos, e um pedido novo cancela o anterior. Quando um celular pede para ser confiado, o PC mostra
um aviso (`notify-send`) com o código e o IP de onde veio o pedido; se não foi você, não confirme.

A confirmação é feita no terminal, e não numa página, porque com o cabo (`adb reverse`) o celular também chega no
computador pelo `127.0.0.1` e poderia confirmar a si mesmo.

```bash
python3 server.py --aparelhos        # lista os celulares confiados
python3 server.py --esquecer sala    # tira a confiança de um celular
```

O PC guarda só o hash da chave de cada celular, em `aparelhos.json` (fora do git, só o seu usuário lê).
Pedidos, confirmações e celulares esquecidos ficam registrados em `execucoes.log`.

### Opções de segurança no `config.json`

- **escutar_em**: `0.0.0.0` (padrão) aceita o celular pelo Wi-Fi e pelo cabo; `127.0.0.1` aceita só o cabo.
  Se você só usa o cabo, prefira `127.0.0.1`.
- **permitir**: controles arriscados que vão chegar nas próximas fases (desligar, reiniciar e suspender o PC).
  Cada um fica desligado até você trocar para `true`.

### Testes

```bash
python3 -m unittest discover -s tests
```

## Iniciar junto com o computador

O servidor roda como serviço do seu usuário (`~/.config/systemd/user/painel-celular.service`):
liga sozinho quando você entra no computador e volta se travar.

```bash
systemctl --user enable --now painel-celular    # ligar o início automático e iniciar agora
systemctl --user disable --now painel-celular   # desligar o início automático e parar
```

Os comandos de iniciar, parar, reiniciar e ver a saída estão em [Comandos do dia a dia](#comandos-do-dia-a-dia).

Com o celular no cabo USB, rode `./iniciar.sh` depois de conectá-lo, para refazer o túnel USB.
Pelo Wi-Fi não precisa.

## Botão Recarregar

Fica no canto inferior esquerdo. Faz o servidor buscar clima, agenda e e-mails de novo na hora
e recarrega a página.
