"""Testes da fase 2: histórico, processos e mídia. Rode com: python3 -m unittest discover -s tests"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import historico  # noqa: E402
import midia  # noqa: E402


class HistoricoTest(unittest.TestCase):
    def test_serie_guarda_e_corta_em_30_minutos(self):
        historico._amostras.clear()
        for i in range(1000):
            historico.guardar(float(i % 100), 50.0, 40, agora=1000 + i * 2)
        s = historico.serie()
        self.assertEqual(len(s["cpu"]), 900)
        self.assertEqual(s["t"][-1], 1000 + 999 * 2)
        self.assertEqual(s["intervalo"], 2)

    def test_processos_le_proc(self):
        r1 = historico.processos()
        r2 = historico.processos()
        self.assertLessEqual(len(r2["ram"]), 5)
        self.assertTrue(r2["ram"], "deveria achar ao menos este processo")
        for p in r2["cpu"]:
            self.assertGreaterEqual(p["cpu"], 0)
        self.assertIn("nucleos", r1)

    def test_ram_pct(self):
        self.assertTrue(0 < historico.ram_pct() <= 100)


class MidiaTest(unittest.TestCase):
    def test_operacao_desconhecida(self):
        self.assertEqual(midia.executar("rm -rf", "spotify", {}), (False, "operação desconhecida"))

    def test_player_precisa_existir(self):
        with mock.patch.object(midia, "tem_playerctl", return_value=True), \
                mock.patch.object(midia, "listar_players", return_value=["spotify"]), \
                mock.patch.object(midia, "_rodar", return_value=(0, "")) as rodar:
            self.assertFalse(midia.executar("proxima", "spotify; reboot", {})[0])
            rodar.assert_not_called()
            self.assertTrue(midia.executar("proxima", "spotify", {})[0])
            rodar.assert_called_once_with(["playerctl", "-p", "spotify", "next"])

    def test_abrir_usa_so_o_config(self):
        with mock.patch.object(midia.shutil, "which", return_value="/usr/bin/xdg-open"), \
                mock.patch.object(midia.subprocess, "Popen") as popen:
            ok, _ = midia.executar("abrir_youtube", "", {"abrir_youtube": ["xdg-open", "https://www.youtube.com"]})
            self.assertTrue(ok)
            self.assertEqual(popen.call_args[0][0], ["xdg-open", "https://www.youtube.com"])
            self.assertFalse(midia.executar("abrir_spotify", "", {"abrir_spotify": "spotify --x"})[0])

    def test_estado_escolhe_quem_toca(self):
        saidas = {
            "spotify": "Paused\tMúsica\tArtista\tÁlbum\thttps://i.scdn.co/x\t200000000\t1000000",
            "firefox.instance_1_2": "Playing\tVídeo\tCanal\t\tfile:///tmp/capa.png\t\t",
        }
        with mock.patch.object(midia, "listar_players", return_value=list(saidas)), \
                mock.patch.object(midia, "volume", return_value=None), \
                mock.patch.object(midia, "tem_playerctl", return_value=True), \
                mock.patch.object(midia, "_rodar", side_effect=lambda a: (0, saidas[a[2]])):
            e = midia.estado(["spotify", "firefox"])
        self.assertEqual(e["ativo"], "firefox.instance_1_2")
        firefox, spotify = e["players"]
        self.assertEqual(firefox["nome"], "Firefox")
        self.assertEqual(firefox["capa"], "")            # file:// não vai para o celular
        self.assertEqual(spotify["capa"], "https://i.scdn.co/x")
        self.assertEqual(spotify["duracao"], 200)
        self.assertEqual(spotify["posicao"], 1)


if __name__ == "__main__":
    unittest.main()
