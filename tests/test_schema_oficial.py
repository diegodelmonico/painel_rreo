import unittest
from pathlib import Path

import duckdb


BASE_DIR = Path(__file__).resolve().parents[1]
SCHEMA_OFICIAL = BASE_DIR / "data" / "database" / "schema_oficial.sql"


class SchemaOficialTest(unittest.TestCase):
    def setUp(self):
        self.con = duckdb.connect(":memory:")
        self.con.execute(
            """
            CREATE TABLE etl_arquivos (
                arquivo_id BIGINT PRIMARY KEY
            );

            CREATE TABLE fato_rreo (
                municipio_id BIGINT,
                valor DOUBLE
            );
            """
        )

    def tearDown(self):
        self.con.close()

    def aplicar_schema(self):
        self.con.execute(SCHEMA_OFICIAL.read_text(encoding="utf-8"))

    def test_migracao_aditiva_e_idempotente(self):
        self.aplicar_schema()
        self.aplicar_schema()

        colunas_fato = {
            row[1]
            for row in self.con.execute("PRAGMA table_info('fato_rreo')").fetchall()
        }

        self.assertIn("arquivo_id", colunas_fato)
        self.assertIn("taxonomia_elemento_id", colunas_fato)
        self.assertIn("taxonomia_medida_elemento_id", colunas_fato)

        tabelas_esperadas = {
            "fonte_oficial",
            "dim_taxonomia_versao",
            "dim_taxonomia_elemento",
            "taxonomia_relacao",
            "dim_pcasp_versao",
            "dim_pcasp_conta",
            "map_rreo_versao",
            "map_rreo_regra",
        }
        tabelas_criadas = {
            row[0]
            for row in self.con.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'main'
                """
            ).fetchall()
        }

        self.assertTrue(tabelas_esperadas.issubset(tabelas_criadas))

    def test_cadeia_de_proveniencia_oficial(self):
        self.aplicar_schema()

        self.con.execute(
            """
            INSERT INTO fonte_oficial (
                fonte_id, tipo_fonte, exercicio, titulo, versao, url_origem
            ) VALUES
                (1, 'taxonomia_siconfi', 2026, 'Taxonomia Siconfi', 'v14',
                 'https://siconfi.tesouro.gov.br/'),
                (2, 'pcasp_federacao', 2026, 'PCASP 2026', '2026',
                 'https://www.gov.br/tesouronacional/'),
                (3, 'mapeamento_rreo_msc', 2026, 'Mapeamento RREO 2026',
                 'MDF 15', 'https://www.siconfi.tesouro.gov.br/');

            INSERT INTO dim_taxonomia_versao
                (taxonomia_versao_id, exercicio, codigo_versao, fonte_id)
            VALUES (1, 2026, 'v14', 1);

            INSERT INTO dim_taxonomia_elemento (
                taxonomia_elemento_id,
                taxonomia_versao_id,
                namespace_prefixo,
                codigo_elemento,
                descricao_original,
                period_type
            ) VALUES
                (1, 1, 'siconfi-cor', 'ReceitaTributaria',
                 'IMPOSTOS, TAXAS E CONTRIBUIÇÕES DE MELHORIA', 'duration'),
                (2, 1, 'siconfi-dim', 'PrevisaoInicialMember',
                 'PREVISÃO INICIAL', NULL);

            INSERT INTO taxonomia_relacao (
                taxonomia_relacao_id,
                taxonomia_versao_id,
                tipo_relacao,
                elemento_origem_id,
                elemento_destino_id,
                role_uri,
                ordem
            ) VALUES (1, 1, 'presentation', 1, 2, 'rreo/anexo1', 1);

            INSERT INTO dim_pcasp_versao
                (pcasp_versao_id, exercicio, edicao, fonte_id)
            VALUES (1, 2026, 'Federação', 2);

            INSERT INTO dim_pcasp_conta (
                pcasp_conta_id,
                pcasp_versao_id,
                codigo,
                descricao_original,
                nivel,
                indicador_federacao
            ) VALUES (1, 1, '5.2.1.1.0.00.00',
                      'PREVISÃO INICIAL DA RECEITA', 7, TRUE);

            INSERT INTO map_rreo_versao (
                mapeamento_versao_id,
                exercicio,
                anexo,
                edicao_mdf,
                fonte_id
            ) VALUES (1, 2026, 'RREO-Anexo 01', 'MDF 15', 3);

            INSERT INTO map_rreo_regra (
                regra_id,
                mapeamento_versao_id,
                taxonomia_elemento_id,
                taxonomia_medida_elemento_id,
                linha_original,
                medida_original,
                criterio_conta_original,
                planilha_origem,
                aba_origem,
                celula_origem
            ) VALUES (
                1, 1, 1, 2,
                'IMPOSTOS, TAXAS E CONTRIBUIÇÕES DE MELHORIA',
                'PREVISÃO INICIAL',
                'CC começada por 5211',
                'RREO - ANEXO 01.xlsx',
                'BO - E,DF,M',
                'D22'
            );
            """
        )

        resultado = self.con.execute(
            """
            SELECT
                tv.exercicio,
                te.codigo_elemento,
                me.codigo_elemento,
                r.criterio_conta_original,
                f.url_origem
            FROM map_rreo_regra r
            JOIN map_rreo_versao mv USING (mapeamento_versao_id)
            JOIN fonte_oficial f ON f.fonte_id = mv.fonte_id
            JOIN dim_taxonomia_elemento te
                ON te.taxonomia_elemento_id = r.taxonomia_elemento_id
            JOIN dim_taxonomia_elemento me
                ON me.taxonomia_elemento_id = r.taxonomia_medida_elemento_id
            JOIN dim_taxonomia_versao tv
                ON tv.taxonomia_versao_id = te.taxonomia_versao_id
            """
        ).fetchone()

        self.assertEqual(resultado[0], 2026)
        self.assertEqual(resultado[1], "ReceitaTributaria")
        self.assertEqual(resultado[2], "PrevisaoInicialMember")
        self.assertEqual(resultado[3], "CC começada por 5211")
        self.assertEqual(resultado[4], "https://www.siconfi.tesouro.gov.br/")


if __name__ == "__main__":
    unittest.main()
