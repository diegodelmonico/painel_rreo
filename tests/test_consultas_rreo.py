import tempfile
import unittest
from pathlib import Path

import duckdb

from pipeline.criar_banco import criar_banco
from services.consultas_rreo import (
    ConsultaRreoError,
    _classificar_ausencia,
    consultar_matriz,
    consultar_matriz_painel,
    listar_anexos,
    listar_contas,
    listar_contas_painel,
    listar_limites_periodos,
)


class ConsultasRreoTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "teste.duckdb"
        criar_banco(self.db_path, aplicar_migracao_oficial=False)

        con = duckdb.connect(str(self.db_path))
        con.execute(
            """
            INSERT INTO dim_municipio VALUES
                (1, 1100015, 'Município A', 'RO'),
                (2, 1200013, 'Município B', 'AC'),
                (3, 1200054, 'Município sem valor', 'AC');

            INSERT INTO dim_periodo VALUES
                (1, 2025, 1, 'B'),
                (2, 2025, 2, 'B'),
                (3, 2026, 1, 'B');

            INSERT INTO dim_anexo VALUES
                (1, 'RREO-Anexo 01', 'Balanço Orçamentário'),
                (2, 'RREO-Anexo 02', 'Despesas por Função');

            INSERT INTO dim_item_rreo VALUES
                (1, 1, 'Padrão', 'ReceitasCorrentes', 'RECEITAS CORRENTES');

            INSERT INTO dim_coluna_rreo VALUES
                (1, 1, 'Até o Bimestre (c)');

            INSERT INTO fato_rreo (
                municipio_id, periodo_id, anexo_id, item_id, coluna_id, valor
            ) VALUES
                (1, 1, 1, 1, 1, 10.0),
                (1, 2, 1, 1, 1, 20.0),
                (2, 1, 1, 1, 1, 30.0);
            """
        )
        con.close()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_classificacao_conservadora_de_ausencias(self):
        self.assertEqual(
            _classificar_ausencia(
                estado_arquivo="publicado", conta_sentinela=False
            ),
            "sem_movimento_provavel",
        )
        self.assertEqual(
            _classificar_ausencia(
                estado_arquivo="publicado", conta_sentinela=True
            ),
            "conta_esperada_ausente",
        )
        self.assertEqual(
            _classificar_ausencia(
                estado_arquivo="possivel_falha_coleta", conta_sentinela=True
            ),
            "possivel_falha_coleta",
        )
        self.assertEqual(
            _classificar_ausencia(
                estado_arquivo="publicado",
                conta_sentinela=True,
                dentro_vigencia=False,
            ),
            "fora_vigencia_taxonomica",
        )

    def test_catalogo_e_matriz_incluem_municipio_sem_valor(self):
        anexos = listar_anexos(self.db_path)
        contas = listar_contas("RREO-Anexo 01", self.db_path)
        matriz = consultar_matriz(
            anexo="RREO-Anexo 01",
            item_id=1,
            coluna_id=1,
            db_path=self.db_path,
        )

        self.assertEqual([item["codigo"] for item in anexos], ["RREO-Anexo 01"])
        self.assertEqual(contas[0]["total_periodos"], 2)
        self.assertEqual([periodo["rotulo"] for periodo in matriz["periodos"]], [
            "2025 · 1º bim",
            "2025 · 2º bim",
        ])
        self.assertEqual(matriz["total_municipios"], 3)
        self.assertEqual(matriz["linhas"][0]["municipio"], "Município B")
        self.assertEqual(matriz["linhas"][0]["valores"], {"1": 30.0})
        self.assertEqual(matriz["linhas"][1]["valores"], {})

    def test_filtros_de_uf_ano_e_bimestre(self):
        matriz = consultar_matriz(
            anexo="RREO-Anexo 01",
            item_id=1,
            coluna_id=1,
            uf="ro",
            ano_inicial=2025,
            ano_final=2025,
            bimestres=[2],
            db_path=self.db_path,
        )

        self.assertEqual(len(matriz["periodos"]), 1)
        self.assertEqual(matriz["periodos"][0]["bimestre"], 2)
        self.assertEqual(matriz["total_municipios"], 1)
        self.assertEqual(matriz["linhas"][0]["valores"], {"2": 20.0})

    def test_interrompe_se_houver_duplicidade_no_grao(self):
        con = duckdb.connect(str(self.db_path))
        con.execute(
            """
            INSERT INTO fato_rreo (
                municipio_id, periodo_id, anexo_id, item_id, coluna_id, valor
            ) VALUES (1, 1, 1, 1, 1, 99.0)
            """
        )
        con.close()

        with self.assertRaisesRegex(ConsultaRreoError, "dupla contagem"):
            consultar_matriz(
                anexo="RREO-Anexo 01",
                item_id=1,
                coluna_id=1,
                db_path=self.db_path,
            )

    def test_painel_anual_usa_exclusivamente_sexto_bimestre(self):
        con = duckdb.connect(str(self.db_path))
        con.execute(
            """
            INSERT INTO dim_periodo VALUES (4, 2025, 6, 'B');
            INSERT INTO fato_rreo (
                municipio_id, periodo_id, anexo_id, item_id, coluna_id, valor
            ) VALUES
                (1, 4, 1, 1, 1, 60.0),
                (2, 4, 1, 1, 1, 70.0),
                (1, 3, 1, 1, 1, 15.0);
            """
        )
        con.close()

        matriz = consultar_matriz_painel(
            visao="receitas",
            tipo="orcamentaria",
            escopo="municipios",
            codigo_conta="ReceitasCorrentes",
            coluna_id=1,
            periodicidade="anual",
            ano_inicial=2025,
            ano_final=2025,
            db_path=self.db_path,
        )

        self.assertEqual(matriz["periodos"][0]["rotulo"], "2025")
        self.assertEqual(matriz["linhas"][0]["valores"], {"2025": 60.0})
        self.assertEqual(matriz["linhas"][1]["valores"], {"2025": 70.0})

        limites = listar_limites_periodos(
            visao="receitas",
            codigo_conta="ReceitasCorrentes",
            coluna_id=1,
            db_path=self.db_path,
        )
        self.assertEqual(limites["ano_inicial"], 2025)
        self.assertEqual(limites["ano_final"], 2026)
        self.assertEqual(limites["ano_anual_inicial"], 2025)
        self.assertEqual(limites["ano_anual_final"], 2025)

    def test_tipo_intraorcamentario_filtra_catalogo(self):
        con = duckdb.connect(str(self.db_path))
        con.execute(
            """
            INSERT INTO dim_item_rreo VALUES
                (2, 1, 'Padrão', 'ReceitasCorrentesIntra', 'RECEITAS CORRENTES');
            INSERT INTO fato_rreo (
                municipio_id, periodo_id, anexo_id, item_id, coluna_id, valor
            ) VALUES (1, 1, 1, 2, 1, 99.0);
            """
        )
        con.close()

        orcamentarias = listar_contas_painel(
            "receitas", "orcamentaria", self.db_path
        )
        intra = listar_contas_painel("receitas", "intra", self.db_path)

        self.assertEqual(
            [item["codigo"] for item in orcamentarias], ["ReceitasCorrentes"]
        )
        self.assertEqual(
            [item["codigo"] for item in intra], ["ReceitasCorrentesIntra"]
        )

    def test_anexo_02_nao_agrupa_funcoes_com_mesmo_codigo(self):
        con = duckdb.connect(str(self.db_path))
        con.execute(
            """
            INSERT INTO dim_item_rreo VALUES
                (2, 2, 'Total das Despesas Exceto Intra-Orçamentárias',
                 'RREO2TotalDespesas', 'Saúde'),
                (3, 2, 'Total das Despesas Exceto Intra-Orçamentárias',
                 'RREO2TotalDespesas', 'Educação');
            INSERT INTO dim_coluna_rreo VALUES
                (2, 2, 'DOTAÇÃO ATUALIZADA (a)');
            INSERT INTO fato_rreo (
                municipio_id, periodo_id, anexo_id, item_id, coluna_id, valor
            ) VALUES
                (1, 3, 2, 2, 2, 40.0),
                (1, 3, 2, 3, 2, 50.0);
            """
        )
        con.close()

        funcoes = listar_contas_painel("funcao", "orcamentaria", self.db_path)
        matriz = consultar_matriz_painel(
            visao="funcao",
            tipo="orcamentaria",
            escopo="municipio",
            codigo_ibge=1100015,
            coluna_id=2,
            periodicidade="bimestral",
            ano_inicial=2026,
            ano_final=2026,
            bimestre_inicial=1,
            bimestre_final=1,
            db_path=self.db_path,
        )

        self.assertEqual([item["conta"] for item in funcoes], ["Educação", "Saúde"])
        self.assertEqual([linha["rotulo"] for linha in matriz["linhas"]], [
            "Educação", "Saúde"
        ])


if __name__ == "__main__":
    unittest.main()
