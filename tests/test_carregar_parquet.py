import tempfile
import unittest
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from pipeline.carregar_parquet import carregar_parquets
from pipeline.converter_historico import SCHEMA_ARQUIVOS, SCHEMA_DADOS


class CarregarParquetTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.pasta = Path(self.temp_dir.name)
        self.db_path = self.pasta / "teste.duckdb"
        self.dados_path = self.pasta / "dados.parquet"
        self.manifesto_path = self.pasta / "manifesto.parquet"

    def tearDown(self):
        self.temp_dir.cleanup()

    def escrever_parquets(self, valor=100.0, hash_a="hash-a"):
        caminho_a = str(self.pasta / "1100015.json.gz")
        caminho_b = str(self.pasta / "1200013.json.gz")
        dados = [
            {
                "exercicio": 2025,
                "periodo": 6,
                "periodicidade": "B",
                "demonstrativo": "RREO",
                "instituicao": "Município A",
                "cod_ibge": 1100015,
                "uf": "RO",
                "populacao": 1000,
                "anexo": "RREO-Anexo 01",
                "esfera": "M",
                "rotulo": "Padrão",
                "coluna": "PREVISÃO INICIAL",
                "cod_conta": "ReceitasCorrentes",
                "conta": "RECEITAS CORRENTES",
                "valor": valor,
                "arquivo_origem": caminho_a,
            }
        ]
        manifesto = [
            {
                "codigo_ibge": 1100015,
                "municipio": "Município A",
                "uf": "RO",
                "ano": 2025,
                "bimestre": 6,
                "anexo": "RREO-Anexo 01",
                "caminho_arquivo": caminho_a,
                "hash_arquivo": hash_a,
                "total_registros": 1,
                "status": "sucesso",
                "erro": None,
            },
            {
                "codigo_ibge": 1200013,
                "municipio": "Município B",
                "uf": "AC",
                "ano": 2025,
                "bimestre": 6,
                "anexo": "RREO-Anexo 01",
                "caminho_arquivo": caminho_b,
                "hash_arquivo": "hash-b",
                "total_registros": 0,
                "status": "vazio",
                "erro": None,
            },
        ]
        pq.write_table(pa.Table.from_pylist(dados, schema=SCHEMA_DADOS), self.dados_path)
        pq.write_table(
            pa.Table.from_pylist(manifesto, schema=SCHEMA_ARQUIVOS),
            self.manifesto_path,
        )

    def test_carga_registra_proveniencia_vazios_e_idempotencia(self):
        self.escrever_parquets()
        primeira = carregar_parquets(
            self.dados_path, self.manifesto_path, self.db_path
        )
        segunda = carregar_parquets(
            self.dados_path, self.manifesto_path, self.db_path
        )

        con = duckdb.connect(str(self.db_path), read_only=True)
        try:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM dim_municipio").fetchone()[0], 2)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM fato_rreo").fetchone()[0], 1)
            self.assertEqual(
                con.execute(
                    "SELECT COUNT(*) FROM fato_rreo WHERE arquivo_id IS NOT NULL"
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                con.execute(
                    "SELECT status_processamento FROM etl_arquivos ORDER BY codigo_ibge"
                ).fetchall(),
                [("sucesso",), ("vazio",)],
            )
        finally:
            con.close()

        self.assertEqual(primeira["fatos_inseridos"], 1)
        self.assertEqual(segunda["fatos_inseridos"], 0)
        self.assertEqual(segunda["ignorados"], 2)

    def test_hash_alterado_substitui_fatos_do_arquivo(self):
        self.escrever_parquets(valor=100.0, hash_a="hash-a")
        carregar_parquets(self.dados_path, self.manifesto_path, self.db_path)

        self.escrever_parquets(valor=250.0, hash_a="hash-a-novo")
        resultado = carregar_parquets(
            self.dados_path, self.manifesto_path, self.db_path
        )

        con = duckdb.connect(str(self.db_path), read_only=True)
        try:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM fato_rreo").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT valor FROM fato_rreo").fetchone()[0], 250.0)
        finally:
            con.close()

        self.assertEqual(resultado["alterados"], 1)
        self.assertEqual(resultado["fatos_inseridos"], 1)


if __name__ == "__main__":
    unittest.main()
