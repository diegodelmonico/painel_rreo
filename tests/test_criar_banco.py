import tempfile
import unittest
from pathlib import Path

import duckdb

from pipeline.criar_banco import criar_banco


class CriarBancoTest(unittest.TestCase):
    def test_cria_banco_novo_com_schema_completo(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "novo.duckdb"

            resultado = criar_banco(db_path)
            criar_banco(db_path)

            self.assertEqual(resultado, db_path)

            con = duckdb.connect(str(db_path), read_only=True)
            try:
                tabelas = {
                    row[0]
                    for row in con.execute(
                        """
                        SELECT table_name
                        FROM information_schema.tables
                        WHERE table_schema = 'main'
                        """
                    ).fetchall()
                }
                colunas_fato = {
                    row[1]
                    for row in con.execute(
                        "PRAGMA table_info('fato_rreo')"
                    ).fetchall()
                }
                fks_fato = {
                    tuple(row[0])
                    for row in con.execute(
                        """
                        SELECT constraint_column_names
                        FROM duckdb_constraints()
                        WHERE table_name = 'fato_rreo'
                          AND constraint_type = 'FOREIGN KEY'
                        """
                    ).fetchall()
                }
            finally:
                con.close()

            self.assertIn("fato_rreo", tabelas)
            self.assertIn("dim_taxonomia_elemento", tabelas)
            self.assertIn("dim_pcasp_conta", tabelas)
            self.assertIn("map_rreo_regra", tabelas)

            self.assertIn("arquivo_id", colunas_fato)
            self.assertIn("taxonomia_elemento_id", colunas_fato)
            self.assertIn("taxonomia_medida_elemento_id", colunas_fato)

            self.assertIn(("arquivo_id",), fks_fato)
            self.assertIn(("taxonomia_elemento_id",), fks_fato)
            self.assertIn(("taxonomia_medida_elemento_id",), fks_fato)

    def test_atualiza_schema_antigo_sem_perder_fatos(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "existente.duckdb"

            con = duckdb.connect(str(db_path))
            con.execute(
                """
                CREATE TABLE fato_rreo (
                    municipio_id BIGINT,
                    periodo_id BIGINT,
                    anexo_id BIGINT,
                    item_id BIGINT,
                    coluna_id BIGINT,
                    valor DOUBLE
                );

                INSERT INTO fato_rreo VALUES (1, 1, 1, 1, 1, 10.5);
                """
            )
            con.close()

            criar_banco(db_path)

            con = duckdb.connect(str(db_path), read_only=True)
            try:
                quantidade = con.execute(
                    "SELECT COUNT(*) FROM fato_rreo"
                ).fetchone()[0]
                valor = con.execute(
                    "SELECT valor FROM fato_rreo"
                ).fetchone()[0]
                colunas = {
                    row[1]
                    for row in con.execute(
                        "PRAGMA table_info('fato_rreo')"
                    ).fetchall()
                }
            finally:
                con.close()

            self.assertEqual(quantidade, 1)
            self.assertEqual(valor, 10.5)
            self.assertIn("arquivo_id", colunas)
            self.assertIn("taxonomia_elemento_id", colunas)
            self.assertIn("taxonomia_medida_elemento_id", colunas)


if __name__ == "__main__":
    unittest.main()
