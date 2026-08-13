import os
from pathlib import Path
from time import perf_counter

import duckdb


BASE_DIR = Path(__file__).resolve().parents[1]
CORE_DB = BASE_DIR / "data" / "database" / "financas.duckdb"
CONSULTA_DB = BASE_DIR / "data" / "database" / "painel_consulta.duckdb"


def construir(core_db: Path = CORE_DB, consulta_db: Path = CONSULTA_DB) -> None:
    inicio = perf_counter()
    temporario = consulta_db.with_suffix(".tmp.duckdb")
    temporario.unlink(missing_ok=True)

    con = duckdb.connect(str(temporario))
    try:
        core_sql = str(core_db).replace("'", "''")
        con.execute(f"ATTACH '{core_sql}' AS core (READ_ONLY)")
        for tabela in (
            "dim_municipio",
            "dim_periodo",
            "dim_anexo",
            "dim_item_rreo",
            "dim_coluna_rreo",
        ):
            con.execute(f"CREATE TABLE {tabela} AS SELECT * FROM core.{tabela}")

        con.execute(
            """
            CREATE TABLE painel_disponibilidade AS
            SELECT
                f.anexo_id,
                f.item_id,
                f.coluna_id,
                MIN(p.ano)::INTEGER AS ano_inicial,
                MAX(p.ano)::INTEGER AS ano_final,
                MIN(p.ano) FILTER (WHERE p.bimestre = 6)::INTEGER
                    AS ano_anual_inicial,
                MAX(p.ano) FILTER (WHERE p.bimestre = 6)::INTEGER
                    AS ano_anual_final,
                arg_min(p.bimestre, p.ano * 10 + p.bimestre)::INTEGER
                    AS primeiro_bimestre,
                arg_max(p.bimestre, p.ano * 10 + p.bimestre)::INTEGER
                    AS ultimo_bimestre,
                COUNT(DISTINCT p.periodo_id)::INTEGER AS total_periodos,
                COUNT(*)::BIGINT AS total_fatos
            FROM core.fato_rreo AS f
            JOIN core.dim_periodo AS p USING (periodo_id)
            GROUP BY f.anexo_id, f.item_id, f.coluna_id
            """
        )
        con.execute(
            "CREATE INDEX idx_painel_disp_item_coluna "
            "ON painel_disponibilidade(item_id, coluna_id)"
        )
        con.execute(
            "CREATE INDEX idx_painel_municipio_codigo "
            "ON dim_municipio(codigo_ibge)"
        )
        con.execute(
            """
            CREATE TABLE painel_cobertura_arquivo AS
            WITH arquivos_oficiais AS (
                SELECT
                    e.arquivo_id,
                    e.codigo_ibge,
                    m.municipio_id,
                    e.ano,
                    e.bimestre,
                    a.anexo_id,
                    e.anexo,
                    e.status_processamento,
                    e.total_registros,
                    e.caminho_arquivo,
                    e.hash_arquivo,
                    e.erro
                FROM core.etl_arquivos AS e
                JOIN dim_municipio AS m USING (codigo_ibge)
                JOIN dim_anexo AS a ON a.codigo = e.anexo
                WHERE lower(e.caminho_arquivo) LIKE '%raw%dados_rreo%'
            )
            SELECT
                atual.*,
                EXISTS (
                    SELECT 1
                    FROM arquivos_oficiais AS outro
                    WHERE outro.codigo_ibge = atual.codigo_ibge
                      AND outro.ano = atual.ano
                      AND outro.bimestre = atual.bimestre
                      AND outro.anexo_id <> atual.anexo_id
                      AND outro.status_processamento = 'sucesso'
                ) AS outro_anexo_publicado,
                CASE
                    WHEN atual.status_processamento = 'sucesso' THEN 'publicado'
                    WHEN atual.status_processamento = 'erro' THEN 'falha_coleta_confirmada'
                    WHEN atual.status_processamento = 'vazio' AND EXISTS (
                        SELECT 1
                        FROM arquivos_oficiais AS outro
                        WHERE outro.codigo_ibge = atual.codigo_ibge
                          AND outro.ano = atual.ano
                          AND outro.bimestre = atual.bimestre
                          AND outro.anexo_id <> atual.anexo_id
                          AND outro.status_processamento = 'sucesso'
                    ) THEN 'possivel_falha_coleta'
                    WHEN atual.status_processamento = 'vazio' THEN 'demonstrativo_nao_encontrado'
                    ELSE 'estado_desconhecido'
                END AS estado_qualidade
            FROM arquivos_oficiais AS atual
            """
        )
        con.execute(
            "CREATE INDEX idx_painel_cobertura_consulta "
            "ON painel_cobertura_arquivo(anexo_id, ano, bimestre, codigo_ibge)"
        )
        con.execute(
            """
            CREATE TABLE painel_metadados AS
            SELECT
                current_timestamp AS construida_em,
                (SELECT count(*) FROM core.fato_rreo) AS total_fatos,
                (SELECT count(*) FROM core.etl_arquivos) AS total_arquivos,
                (SELECT count(*) FROM dim_municipio) AS total_municipios,
                (SELECT count(*) FROM painel_cobertura_arquivo) AS arquivos_oficiais
            """
        )
        con.execute("CHECKPOINT")
    finally:
        con.close()

    os.replace(temporario, consulta_db)
    tamanho_mb = consulta_db.stat().st_size / 1024 / 1024
    print(f"Camada de consulta criada: {consulta_db}")
    print(f"Tamanho: {tamanho_mb:.2f} MiB")
    print(f"Duração: {perf_counter() - inicio:.2f} segundos")


if __name__ == "__main__":
    construir()
