# Painel no celular antigo

Uma página em tela cheia com relógio, clima, status do PC, agenda e e-mails não lidos.
O servidor roda no computador e o celular só abre a página.

## Rodar

```bash
./iniciar.sh
```

O script cria o ambiente Python na primeira vez e sobe o servidor na porta 8765.
Se o celular estiver no `adb`, ele também cria o túnel USB (`adb reverse`), mantém a tela
ligada enquanto o celular carrega e abre a página no navegador do celular.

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

## Iniciar junto com o computador

O servidor roda como serviço do seu usuário (`~/.config/systemd/user/painel-celular.service`):
liga sozinho quando você entra no computador e volta se travar.

```bash
systemctl --user restart painel-celular   # depois de mudar o config.json
systemctl --user status painel-celular    # ver se está rodando
systemctl --user disable --now painel-celular   # desligar o início automático
```

Com o celular no cabo USB, rode `./iniciar.sh` depois de conectá-lo, para refazer o túnel USB.
Pelo Wi-Fi não precisa.

## Botão Recarregar

Fica no canto inferior esquerdo. Faz o servidor buscar clima, agenda e e-mails de novo na hora
e recarrega a página.
