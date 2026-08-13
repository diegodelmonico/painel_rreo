from __future__ import annotations

import argparse
import time
from pathlib import Path

import duckdb

from pipeline.criar_banco import criar_banco


BASE_DIR = Path(__file__).resolve().parents[1]
DB_PATH = BASE_DIR / "data" / "database" / "financas.duckdb"
PARQUET_DIR = BASE_DIR / "data" / "processed" / "rreo_parquet"


class CargaParquetError(Exception):
    """Falha de validação que impede uma carga segura no core analítico."""


def _sql_path(caminho: Path) -> str:
    return str(caminho.resolve()).replace("'", "''")


def _max_id(con: duckdb.DuckDBPyConnection, tabela: str, coluna: str) -> int:
    return int(
        con.execute(
            f"SELECT COALESCE(MAX({coluna}), 0) FROM {tabela}"
        ).fetchone()[0]
    )


def validar_parquets(
    con: duckdb.DuckDBPyConnection,
    dados_path: Path,
    manifesto_path: Path,
) -> dict:
    if not dados_path.exists():
        raise CargaParquetError(f"Parquet de dados não encontrado: {dados_path}")
    if not manifesto_path.exists():
        raise CargaParquetError(f"Manifesto não encontrado: {manifesto_path}")

    con.execute(
        f"""
        CREATE OR REPLACE TEMP VIEW stage_dados_raw AS
        SELECT * FROM read_parquet('{_sql_path(dados_path)}');

        CREATE OR REPLACE TEMP VIEW stage_manifesto_raw AS
        SELECT * FROM read_parquet('{_sql_path(manifesto_path)}');
        """
    )

    colunas_manifesto = {
        linha[0]
        for linha in con.execute("DESCRIBE stage_manifesto_raw").fetchall()
    }
    obrigatorias_manifesto = {
        "codigo_ibge",
        "municipio",
        "uf",
        "ano",
        "bimestre",
        "anexo",
        "caminho_arquivo",
        "hash_arquivo",
        "total_registros",
        "status",
        "erro",
    }
    ausentes = obrigatorias_manifesto - colunas_manifesto
    if ausentes:
        raise CargaParquetError(
            "Manifesto incompatível; colunas ausentes: " + ", ".join(sorted(ausentes))
        )

    total_arquivos = con.execute("SELECT COUNT(*) FROM stage_manifesto_raw").fetchone()[0]
    total_dados = con.execute("SELECT COUNT(*) FROM stage_dados_raw").fetchone()[0]
    if total_arquivos == 0:
        raise CargaParquetError("O manifesto está vazio.")

    duplicados = con.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT caminho_arquivo
            FROM stage_manifesto_raw
            GROUP BY caminho_arquivo
            HAVING COUNT(*) > 1
        )
        """
    ).fetchone()[0]
    if duplicados:
        raise CargaParquetError("O manifesto contém caminhos duplicados.")

    invalidos = con.execute(
        """
        SELECT COUNT(*)
        FROM stage_manifesto_raw
        WHERE status NOT IN ('sucesso', 'vazio')
           OR codigo_ibge IS NULL
           OR ano IS NULL
           OR bimestre NOT BETWEEN 1 AND 6
           OR anexo IS NULL
           OR caminho_arquivo IS NULL
           OR hash_arquivo IS NULL
           OR total_registros IS NULL
           OR total_registros < 0
        """
    ).fetchone()[0]
    if invalidos:
        raise CargaParquetError(
            f"O manifesto possui {invalidos} arquivo(s) inválido(s) ou com erro."
        )

    dados_sem_manifesto = con.execute(
        """
        SELECT COUNT(*)
        FROM stage_dados_raw AS d
        LEFT JOIN stage_manifesto_raw AS m
          ON m.caminho_arquivo = d.arquivo_origem
        WHERE m.caminho_arquivo IS NULL
        """
    ).fetchone()[0]
    if dados_sem_manifesto:
        raise CargaParquetError(
            f"Há {dados_sem_manifesto} registro(s) sem arquivo no manifesto."
        )

    divergencias = con.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT
                m.caminho_arquivo,
                m.status,
                m.total_registros,
                COUNT(d.arquivo_origem) AS registros_parquet
            FROM stage_manifesto_raw AS m
            LEFT JOIN stage_dados_raw AS d
              ON d.arquivo_origem = m.caminho_arquivo
            GROUP BY m.caminho_arquivo, m.status, m.total_registros
            HAVING COUNT(d.arquivo_origem) <> m.total_registros
                OR (m.status = 'vazio' AND COUNT(d.arquivo_origem) <> 0)
                OR (m.status = 'sucesso' AND COUNT(d.arquivo_origem) = 0)
        )
        """
    ).fetchone()[0]
    if divergencias:
        raise CargaParquetError(
            f"O manifesto diverge dos dados em {divergencias} arquivo(s)."
        )

    campos_invalidos = con.execute(
        """
        SELECT COUNT(*)
        FROM stage_dados_raw
        WHERE exercicio IS NULL
           OR periodo NOT BETWEEN 1 AND 6
           OR periodicidade IS NULL
           OR cod_ibge IS NULL
           OR anexo IS NULL
           OR coluna IS NULL
           OR conta IS NULL
        """
    ).fetchone()[0]
    if campos_invalidos:
        raise CargaParquetError(
            f"Há {campos_invalidos} registro(s) sem campos estruturais obrigatórios."
        )

    conflitos_populacao = con.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT cod_ibge, exercicio
            FROM stage_dados_raw
            WHERE populacao IS NOT NULL
            GROUP BY cod_ibge, exercicio
            HAVING COUNT(DISTINCT populacao) > 1
        )
        """
    ).fetchone()[0]
    if conflitos_populacao:
        raise CargaParquetError(
            "A população varia dentro do mesmo município/exercício em "
            f"{conflitos_populacao} caso(s)."
        )

    return {
        "arquivos": int(total_arquivos),
        "registros": int(total_dados),
        "vazios": int(
            con.execute(
                "SELECT COUNT(*) FROM stage_manifesto_raw WHERE status = 'vazio'"
            ).fetchone()[0]
        ),
    }


def _preparar_arquivos(con: duckdb.DuckDBPyConnection) -> dict:
    duplicados_existentes = con.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT caminho_arquivo
            FROM etl_arquivos
            GROUP BY caminho_arquivo
            HAVING COUNT(*) > 1
        )
        """
    ).fetchone()[0]
    if duplicados_existentes:
        raise CargaParquetError(
            "etl_arquivos possui caminhos duplicados; corrija antes da carga."
        )

    max_arquivo_id = _max_id(con, "etl_arquivos", "arquivo_id")
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE stage_arquivos AS
        SELECT
            CASE
                WHEN e.arquivo_id IS NOT NULL THEN e.arquivo_id
                ELSE {max_arquivo_id} + ROW_NUMBER() OVER (ORDER BY m.caminho_arquivo)
            END AS arquivo_id,
            e.arquivo_id AS arquivo_id_existente,
            m.codigo_ibge,
            m.municipio,
            m.uf,
            m.ano,
            m.bimestre,
            m.anexo,
            m.caminho_arquivo,
            m.hash_arquivo,
            m.total_registros,
            m.status,
            m.erro,
            (
                e.arquivo_id IS NULL
                OR e.hash_arquivo IS DISTINCT FROM m.hash_arquivo
                OR e.status_processamento IS DISTINCT FROM m.status
            ) AS precisa_processar
        FROM stage_manifesto_raw AS m
        LEFT JOIN etl_arquivos AS e
          ON e.caminho_arquivo = m.caminho_arquivo
        """
    )

    novos, alterados, ignorados = con.execute(
        """
        SELECT
            COUNT(*) FILTER (WHERE arquivo_id_existente IS NULL),
            COUNT(*) FILTER (
                WHERE arquivo_id_existente IS NOT NULL AND precisa_processar
            ),
            COUNT(*) FILTER (WHERE NOT precisa_processar)
        FROM stage_arquivos
        """
    ).fetchone()
    return {
        "novos": int(novos),
        "alterados": int(alterados),
        "ignorados": int(ignorados),
    }


def _inserir_dimensoes(con: duckdb.DuckDBPyConnection) -> None:
    max_anexo = _max_id(con, "dim_anexo", "anexo_id")
    con.execute(
        f"""
        INSERT INTO dim_anexo (anexo_id, codigo, descricao)
        SELECT
            {max_anexo} + ROW_NUMBER() OVER (ORDER BY codigo),
            codigo,
            codigo
        FROM (
            SELECT DISTINCT anexo AS codigo
            FROM stage_arquivos
        ) AS origem
        WHERE NOT EXISTS (
            SELECT 1 FROM dim_anexo AS destino WHERE destino.codigo = origem.codigo
        )
        """
    )

    max_municipio = _max_id(con, "dim_municipio", "municipio_id")
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE stage_municipios AS
        SELECT
            codigo_ibge,
            any_value(municipio) FILTER (WHERE municipio IS NOT NULL) AS nome,
            any_value(uf) FILTER (WHERE uf IS NOT NULL) AS uf
        FROM stage_arquivos
        GROUP BY codigo_ibge;

        INSERT INTO dim_municipio (municipio_id, codigo_ibge, nome, uf)
        SELECT
            {max_municipio} + ROW_NUMBER() OVER (ORDER BY s.codigo_ibge),
            s.codigo_ibge,
            s.nome,
            s.uf
        FROM stage_municipios AS s
        WHERE NOT EXISTS (
            SELECT 1 FROM dim_municipio AS d WHERE d.codigo_ibge = s.codigo_ibge
        );

        UPDATE dim_municipio AS d
        SET nome = COALESCE(s.nome, d.nome),
            uf = COALESCE(s.uf, d.uf)
        FROM stage_municipios AS s
        WHERE d.codigo_ibge = s.codigo_ibge;
        """
    )

    max_periodo = _max_id(con, "dim_periodo", "periodo_id")
    con.execute(
        f"""
        INSERT INTO dim_periodo (periodo_id, ano, bimestre, periodicidade)
        SELECT
            {max_periodo} + ROW_NUMBER() OVER (
                ORDER BY exercicio, periodo, periodicidade
            ),
            exercicio,
            periodo,
            periodicidade
        FROM (
            SELECT DISTINCT exercicio, periodo, periodicidade
            FROM stage_dados_raw
        ) AS s
        WHERE NOT EXISTS (
            SELECT 1
            FROM dim_periodo AS d
            WHERE d.ano = s.exercicio
              AND d.bimestre = s.periodo
              AND d.periodicidade = s.periodicidade
        )
        """
    )

    max_item = _max_id(con, "dim_item_rreo", "item_id")
    con.execute(
        f"""
        INSERT INTO dim_item_rreo (
            item_id, anexo_id, rotulo, cod_conta, conta_original
        )
        SELECT
            {max_item} + ROW_NUMBER() OVER (
                ORDER BY s.anexo_id, s.cod_conta, s.conta, s.rotulo
            ),
            s.anexo_id,
            s.rotulo,
            s.cod_conta,
            s.conta
        FROM (
            SELECT DISTINCT
                a.anexo_id,
                d.rotulo,
                d.cod_conta,
                d.conta
            FROM stage_dados_raw AS d
            JOIN stage_arquivos AS arq
              ON arq.caminho_arquivo = d.arquivo_origem
            JOIN dim_anexo AS a ON a.codigo = arq.anexo
        ) AS s
        WHERE NOT EXISTS (
            SELECT 1
            FROM dim_item_rreo AS i
            WHERE i.anexo_id = s.anexo_id
              AND i.rotulo IS NOT DISTINCT FROM s.rotulo
              AND i.cod_conta IS NOT DISTINCT FROM s.cod_conta
              AND i.conta_original IS NOT DISTINCT FROM s.conta
        )
        """
    )

    max_coluna = _max_id(con, "dim_coluna_rreo", "coluna_id")
    con.execute(
        f"""
        INSERT INTO dim_coluna_rreo (coluna_id, anexo_id, nome_original)
        SELECT
            {max_coluna} + ROW_NUMBER() OVER (
                ORDER BY s.anexo_id, s.coluna
            ),
            s.anexo_id,
            s.coluna
        FROM (
            SELECT DISTINCT a.anexo_id, d.coluna
            FROM stage_dados_raw AS d
            JOIN stage_arquivos AS arq
              ON arq.caminho_arquivo = d.arquivo_origem
            JOIN dim_anexo AS a ON a.codigo = arq.anexo
        ) AS s
        WHERE NOT EXISTS (
            SELECT 1
            FROM dim_coluna_rreo AS c
            WHERE c.anexo_id = s.anexo_id
              AND c.nome_original = s.coluna
        )
        """
    )

    con.execute(
        """
        INSERT INTO fato_populacao (municipio_id, ano, populacao)
        SELECT
            m.municipio_id,
            p.exercicio,
            p.populacao
        FROM (
            SELECT cod_ibge, exercicio, MAX(populacao) AS populacao
            FROM stage_dados_raw
            WHERE populacao IS NOT NULL
            GROUP BY cod_ibge, exercicio
        ) AS p
        JOIN dim_municipio AS m ON m.codigo_ibge = p.cod_ibge
        ON CONFLICT (municipio_id, ano)
        DO UPDATE SET populacao = EXCLUDED.populacao
        """
    )


def _preparar_fatos(con: duckdb.DuckDBPyConnection) -> int:
    con.execute(
        """
        CREATE OR REPLACE TEMP TABLE stage_fatos AS
        SELECT
            m.municipio_id,
            p.periodo_id,
            a.anexo_id,
            i.item_id,
            c.coluna_id,
            arq.arquivo_id,
            d.valor
        FROM stage_dados_raw AS d
        JOIN stage_arquivos AS arq
          ON arq.caminho_arquivo = d.arquivo_origem
         AND arq.precisa_processar
         AND arq.status = 'sucesso'
        JOIN dim_municipio AS m ON m.codigo_ibge = d.cod_ibge
        JOIN dim_periodo AS p
          ON p.ano = d.exercicio
         AND p.bimestre = d.periodo
         AND p.periodicidade = d.periodicidade
        JOIN dim_anexo AS a ON a.codigo = arq.anexo
        JOIN dim_item_rreo AS i
          ON i.anexo_id = a.anexo_id
         AND i.rotulo IS NOT DISTINCT FROM d.rotulo
         AND i.cod_conta IS NOT DISTINCT FROM d.cod_conta
         AND i.conta_original IS NOT DISTINCT FROM d.conta
        JOIN dim_coluna_rreo AS c
          ON c.anexo_id = a.anexo_id
         AND c.nome_original = d.coluna
        """
    )

    esperados = con.execute(
        """
        SELECT COALESCE(SUM(total_registros), 0)
        FROM stage_arquivos
        WHERE precisa_processar AND status = 'sucesso'
        """
    ).fetchone()[0]
    mapeados = con.execute("SELECT COUNT(*) FROM stage_fatos").fetchone()[0]
    if mapeados != esperados:
        raise CargaParquetError(
            f"Falha no mapeamento dimensional: {mapeados} de {esperados} fatos."
        )

    duplicidades = con.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT municipio_id, periodo_id, anexo_id, item_id, coluna_id
            FROM stage_fatos
            GROUP BY municipio_id, periodo_id, anexo_id, item_id, coluna_id
            HAVING COUNT(*) > 1
        )
        """
    ).fetchone()[0]
    if duplicidades:
        print(
            "ALERTA DE QUALIDADE: "
            f"{duplicidades} grão(s) possuem mais de um registro no RAW; "
            "todos serão preservados sem agregação."
        )

    return int(mapeados)


def _gravar_carga(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        """
        UPDATE etl_arquivos AS e
        SET codigo_ibge = s.codigo_ibge,
            ano = s.ano,
            bimestre = s.bimestre,
            anexo = s.anexo,
            hash_arquivo = s.hash_arquivo,
            total_registros = s.total_registros,
            status_processamento = 'processando',
            data_processamento = CURRENT_TIMESTAMP,
            erro = NULL
        FROM stage_arquivos AS s
        WHERE s.precisa_processar
          AND s.arquivo_id_existente IS NOT NULL
          AND e.arquivo_id = s.arquivo_id;

        INSERT INTO etl_arquivos (
            arquivo_id, codigo_ibge, ano, bimestre, anexo,
            caminho_arquivo, hash_arquivo, total_registros,
            status_processamento, data_processamento, erro
        )
        SELECT
            arquivo_id, codigo_ibge, ano, bimestre, anexo,
            caminho_arquivo, hash_arquivo, total_registros,
            'processando', CURRENT_TIMESTAMP, NULL
        FROM stage_arquivos
        WHERE precisa_processar AND arquivo_id_existente IS NULL;

        DELETE FROM fato_rreo
        WHERE arquivo_id IN (
            SELECT arquivo_id
            FROM stage_arquivos
            WHERE precisa_processar AND arquivo_id_existente IS NOT NULL
        );

        INSERT INTO fato_rreo (
            municipio_id, periodo_id, anexo_id, item_id,
            coluna_id, arquivo_id, valor
        )
        SELECT
            municipio_id, periodo_id, anexo_id, item_id,
            coluna_id, arquivo_id, valor
        FROM stage_fatos;

        UPDATE etl_arquivos AS e
        SET status_processamento = s.status,
            total_registros = s.total_registros,
            hash_arquivo = s.hash_arquivo,
            data_processamento = CURRENT_TIMESTAMP,
            erro = s.erro
        FROM stage_arquivos AS s
        WHERE s.precisa_processar AND e.arquivo_id = s.arquivo_id;
        """
    )


def carregar_parquets(
    dados_path: Path | str,
    manifesto_path: Path | str,
    db_path: Path | str = DB_PATH,
) -> dict:
    dados_path = Path(dados_path)
    manifesto_path = Path(manifesto_path)
    db_path = Path(db_path)
    inicio = time.time()

    criar_banco(db_path)
    con = duckdb.connect(str(db_path))
    try:
        validacao = validar_parquets(con, dados_path, manifesto_path)
        arquivos = _preparar_arquivos(con)
        if arquivos["novos"] == 0 and arquivos["alterados"] == 0:
            return {
                **validacao,
                **arquivos,
                "fatos_inseridos": 0,
                "duracao_segundos": round(time.time() - inicio, 3),
            }

        con.execute("BEGIN TRANSACTION")
        try:
            _inserir_dimensoes(con)
            fatos_inseridos = _preparar_fatos(con)
            _gravar_carga(con)
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
    finally:
        con.close()

    return {
        **validacao,
        **arquivos,
        "fatos_inseridos": fatos_inseridos,
        "duracao_segundos": round(time.time() - inicio, 3),
    }


def caminhos_padrao(ano: int, anexo: int, bimestre: int | None) -> tuple[Path, Path]:
    sufixo = f"_bimestre_{bimestre:02d}" if bimestre else ""
    pasta = PARQUET_DIR / str(ano)
    dados = pasta / f"anexo_{anexo:02d}{sufixo}.parquet"
    manifesto = pasta / f"anexo_{anexo:02d}{sufixo}_arquivos.parquet"
    return dados, manifesto


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Carrega Parquets RREO no DuckDB com proveniência e idempotência."
    )
    parser.add_argument("--ano", type=int, required=True)
    parser.add_argument("--anexo", type=int, choices=[1, 2], required=True)
    parser.add_argument("--bimestre", type=int, choices=range(1, 7))
    parser.add_argument("--db", type=Path, default=DB_PATH)
    args = parser.parse_args()

    dados, manifesto = caminhos_padrao(args.ano, args.anexo, args.bimestre)
    resultado = carregar_parquets(dados, manifesto, args.db)

    print("Carga concluída")
    for chave, valor in resultado.items():
        print(f"{chave}: {valor}")


if __name__ == "__main__":
    main()
