"""Testes da medição de carga sem VMs ou tráfego de rede."""
import base64
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import ensaio_carga as carga


class Carga(unittest.TestCase):
    def test_espaco_minimo(self):
        self.assertEqual(carga.espaco_minimo(4096, 2, 200), 4096 + 1200 * carga.MIB)
        self.assertEqual(carga.espaco_minimo(4096, 4, 200), 4096 + 2600 * carga.MIB)

    def test_metainfo(self):
        bloco = b'x' * carga.MIB
        dados = base64.b64decode(carga.metainfo(bloco, 'carga2.bin', 200))
        self.assertEqual(dados, b'd4:infod6:lengthi209715200e4:name10:carga2.bin'
                         b'12:piece lengthi1048576e6:pieces4000:' + hashlib.sha1(bloco).digest() * 200 + b'ee')

    @patch("ensaio_carga.time.sleep")
    def test_observacao_repete_apos_timeout(self, esperar):
        limite = carga.subprocess.TimeoutExpired(["agente"], 200)
        ler = Mock(side_effect=[limite, {"completedLength": "4096"}])
        self.assertEqual(carga.observar("a", ler)["completedLength"], "4096")
        esperar.assert_called_once_with(5)

    @patch("ensaio_carga.time.sleep")
    def test_erro_sem_argumentos_rpc(self, esperar):
        ler = Mock(side_effect=carga.subprocess.TimeoutExpired(["token-privado"], 200))
        with self.assertRaisesRegex(RuntimeError, "^a: falha persistente na medição$"):
            carga.observar("a", ler)
        self.assertEqual(ler.call_count, 3)

    def test_amostra(self):
        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            for i in (1, 2):
                proc = pasta / str(i)
                proc.mkdir()
                (proc / 'statm').write_text('300 256 0')
                (proc / 'io').write_text('read_bytes: 1048576\nwrite_bytes: 3145728\n')
            disco = pasta / 'disco.qcow2'
            with disco.open('wb') as arq:
                arq.truncate(32 * carga.MIB)
            with patch.object(carga.os, 'sysconf', return_value=4096):
                m = carga.amostra([pasta / '1', pasta / '2'], [disco])
            self.assertEqual((m['rss'], m['leitura'], m['escrita']), (2, 2, 6))
            self.assertEqual(m['discos'], [disco.stat().st_blocks * 512 / carga.MIB])
