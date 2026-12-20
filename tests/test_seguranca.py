"""Testes do celular confiado. Rode com: python3 -m unittest discover -s tests"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import seguranca  # noqa: E402


class PareamentoTest(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        caminhos = {
            "APARELHOS_PATH": os.path.join(self.pasta.name, "aparelhos.json"),
            "PENDENTE_PATH": os.path.join(self.pasta.name, "pendente.json"),
            "LOG_PATH": os.path.join(self.pasta.name, "execucoes.log"),
        }
        self.patches = [mock.patch.object(seguranca, k, v) for k, v in caminhos.items()]
        self.patches.append(mock.patch.object(seguranca, "_avisar_no_pc", lambda *a: None))
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.pasta.cleanup()

    def test_fluxo_completo(self):
        r = seguranca.pedir_pareamento("127.0.0.1", "Android", agora=1000)
        self.assertEqual(len(r["codigo"]), 6)
        self.assertEqual(seguranca.concluir_pareamento(r["pedido"], agora=1001), ("pendente", None))
        ok, _ = seguranca.confiar(r["codigo"], "sala", agora=1002)
        self.assertTrue(ok)
        estado, chave = seguranca.concluir_pareamento(r["pedido"], agora=1003)
        self.assertEqual(estado, "confiado")
        self.assertTrue(seguranca.chave_valida(chave))
        self.assertFalse(seguranca.chave_valida("outra"))
        self.assertEqual(seguranca.listar_aparelhos()[0]["nome"], "sala")
        # a chave não fica em texto puro no disco
        with open(seguranca.APARELHOS_PATH) as f:
            self.assertNotIn(chave, f.read())
        self.assertEqual(oct(os.stat(seguranca.APARELHOS_PATH).st_mode & 0o777), "0o600")
        # o pedido acabou: não dá para concluir de novo
        self.assertEqual(seguranca.concluir_pareamento(r["pedido"], agora=1004)[0], "expirado")

    def test_codigo_errado(self):
        r = seguranca.pedir_pareamento("127.0.0.1", "", agora=1000)
        errado = "000000" if r["codigo"] != "000000" else "111111"
        self.assertFalse(seguranca.confiar(errado, agora=1001)[0])
        self.assertEqual(seguranca.concluir_pareamento(r["pedido"], agora=1002)[0], "pendente")

    def test_codigo_expira(self):
        r = seguranca.pedir_pareamento("127.0.0.1", "", agora=1000)
        self.assertFalse(seguranca.confiar(r["codigo"], agora=1000 + seguranca.VALIDADE_CODIGO + 1)[0])
        self.assertEqual(seguranca.concluir_pareamento(r["pedido"], agora=1200)[0], "expirado")

    def test_pedido_novo_substitui_o_anterior(self):
        r1 = seguranca.pedir_pareamento("10.0.0.2", "", agora=1000)
        r2 = seguranca.pedir_pareamento("10.0.0.3", "", agora=1001)
        if r1["codigo"] != r2["codigo"]:
            self.assertFalse(seguranca.confiar(r1["codigo"], agora=1002)[0])
        self.assertEqual(seguranca.concluir_pareamento(r1["pedido"], agora=1002)[0], "expirado")
        self.assertTrue(seguranca.confiar(r2["codigo"], agora=1003)[0])

    def test_esquecer(self):
        r = seguranca.pedir_pareamento("127.0.0.1", "", agora=1000)
        seguranca.confiar(r["codigo"], agora=1001)
        _, chave = seguranca.concluir_pareamento(r["pedido"], agora=1002)
        nome = seguranca.listar_aparelhos()[0]["nome"]
        self.assertEqual(nome, "celular-1")
        self.assertTrue(seguranca.esquecer(nome))
        self.assertFalse(seguranca.chave_valida(chave))
        self.assertFalse(seguranca.esquecer(nome))

    def test_origem_e_cookie(self):
        self.assertTrue(seguranca.origem_permitida(None, "localhost:8765"))
        self.assertTrue(seguranca.origem_permitida("http://localhost:8765", "localhost:8765"))
        self.assertFalse(seguranca.origem_permitida("http://outro.site", "localhost:8765"))
        self.assertEqual(seguranca.chave_do_cookie("a=1; painel_chave=xyz"), "xyz")
        self.assertIsNone(seguranca.chave_do_cookie("a=1"))


if __name__ == "__main__":
    unittest.main()
