from pathlib import Path
import json
import duckdb


BASE_DIR = Path(__file__).resolve().parents[1]
DB_PATH = BASE_DIR / "data" / "database" / "financas.duckdb"
AMOSTRA_DIR = BASE_DIR / "data" / "processed" / "amostra"


def proximo_id(con, tabela, coluna):
    valor = con.execute(
        f"SELECT COALESCE(MAX({coluna}), 0) + 1 FROM {tabela}"
    ).fetchone()[0]
    return int(valor)


def obter_ou_criar_municipio(con, codigo_ibge, nome, uf):
    row = con.execute(
        "SELECT municipio_id FROM dim_municipio WHERE codigo_ibge = ?",
        [codigo_ibge],
    ).fetchone()

    if row:
        return row[0]

    municipio_id = proximo_id(con, "dim_municipio", "municipio_id")

    con.execute(
        """
        INSERT INTO dim_municipio
        (municipio_id, codigo_ibge, nome, uf)
        VALUES (?, ?, ?, ?)
        """,
        [municipio_id, codigo_ibge, nome, uf],
    )

    return municipio_id


def obter_ou_criar_periodo(con, ano, bimestre, periodicidade):
    row = con.execute(
        """
        SELECT periodo_id
        FROM dim_periodo
        WHERE ano = ? AND bimestre = ? AND periodicidade = ?
        """,
        [ano, bimestre, periodicidade],
    ).fetchone()

    if row:
        return row[0]

    periodo_id = proximo_id(con, "dim_periodo", "periodo_id")

    con.execute(
        """
        INSERT INTO dim_periodo
        (periodo_id, ano, bimestre, periodicidade)
        VALUES (?, ?, ?, ?)
        """,
        [periodo_id, ano, bimestre, periodicidade],
    )

    return periodo_id


def obter_ou_criar_anexo(con, anexo):
    row = con.execute(
        "SELECT anexo_id FROM dim_anexo WHERE codigo = ?",
        [anexo],
    ).fetchone()

    if row:
        return row[0]

    anexo_id = proximo_id(con, "dim_anexo", "anexo_id")

    con.execute(
        """
        INSERT INTO dim_anexo
        (anexo_id, codigo, descricao)
        VALUES (?, ?, ?)
        """,
        [anexo_id, anexo, anexo],
    )

    return anexo_id


def obter_ou_criar_item(con, anexo_id, rotulo, cod_conta, conta):
    row = con.execute(
        """
        SELECT item_id
        FROM dim_item_rreo
        WHERE anexo_id = ?
          AND cod_conta IS NOT DISTINCT FROM ?
          AND conta_original IS NOT DISTINCT FROM ?
          AND rotulo IS NOT DISTINCT FROM ?
        """,
        [anexo_id, cod_conta, conta, rotulo],
    ).fetchone()

    if row:
        return row[0]

    item_id = proximo_id(con, "dim_item_rreo", "item_id")

    con.execute(
        """
        INSERT INTO dim_item_rreo
        (item_id, anexo_id, rotulo, cod_conta, conta_original)
        VALUES (?, ?, ?, ?, ?)
        """,
        [item_id, anexo_id, rotulo, cod_conta, conta],
    )

    return item_id


def obter_ou_criar_coluna(con, anexo_id, coluna):
    row = con.execute(
        """
        SELECT coluna_id
        FROM dim_coluna_rreo
        WHERE anexo_id = ?
          AND nome_original = ?
        """,
        [anexo_id, coluna],
    ).fetchone()

    if row:
        return row[0]

    coluna_id = proximo_id(con, "dim_coluna_rreo", "coluna_id")

    con.execute(
        """
        INSERT INTO dim_coluna_rreo
        (coluna_id, anexo_id, nome_original)
        VALUES (?, ?, ?)
        """,
        [coluna_id, anexo_id, coluna],
    )

    return coluna_id


def carregar_arquivo(con, caminho):
    dados_arquivo = json.loads(caminho.read_text(encoding="utf-8"))

    codigo_ibge = dados_arquivo["codigo_ibge"]
    municipio = dados_arquivo["municipio"]
    uf = dados_arquivo["uf"]
    ano = dados_arquivo["ano"]
    bimestre = dados_arquivo["periodo"]
    anexo = dados_arquivo["anexo"]

    ja_processado = con.execute(
        """
        SELECT 1
        FROM etl_arquivos
        WHERE caminho_arquivo = ?
          AND status_processamento = 'sucesso'
        """,
        [str(caminho)],
    ).fetchone()

    if ja_processado:
        print(f"IGNORADO: {caminho.name}")
        return

    registros = dados_arquivo.get("dados", [])

    if not registros:
        print(f"VAZIO: {caminho.name}")
        return

    periodicidade = registros[0].get("periodicidade", "B")
    populacao = registros[0].get("populacao")

    municipio_id = obter_ou_criar_municipio(
        con, codigo_ibge, municipio, uf
    )

    periodo_id = obter_ou_criar_periodo(
        con, ano, bimestre, periodicidade
    )

    anexo_id = obter_ou_criar_anexo(con, anexo)

    if populacao is not None:
        con.execute(
            """
            INSERT OR REPLACE INTO fato_populacao
            (municipio_id, ano, populacao)
            VALUES (?, ?, ?)
            """,
            [municipio_id, ano, populacao],
        )

    for registro in registros:
        item_id = obter_ou_criar_item(
            con,
            anexo_id,
            registro.get("rotulo"),
            registro.get("cod_conta"),
            registro.get("conta"),
        )

        coluna_id = obter_ou_criar_coluna(
            con,
            anexo_id,
            registro.get("coluna"),
        )

        con.execute(
            """
            INSERT INTO fato_rreo
            (
                municipio_id,
                periodo_id,
                anexo_id,
                item_id,
                coluna_id,
                valor
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                municipio_id,
                periodo_id,
                anexo_id,
                item_id,
                coluna_id,
                registro.get("valor"),
            ],
        )

    arquivo_id = proximo_id(con, "etl_arquivos", "arquivo_id")

    con.execute(
        """
        INSERT INTO etl_arquivos
        (
            arquivo_id,
            codigo_ibge,
            ano,
            bimestre,
            anexo,
            caminho_arquivo,
            total_registros,
            status_processamento,
            data_processamento
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, 'sucesso', CURRENT_TIMESTAMP)
        """,
        [
            arquivo_id,
            codigo_ibge,
            ano,
            bimestre,
            anexo,
            str(caminho),
            len(registros),
        ],
    )

    print(f"OK: {caminho.name} -> {len(registros)} registros")


def main():
    con = duckdb.connect(str(DB_PATH))

    arquivos = sorted(AMOSTRA_DIR.glob("*.json"))

    for caminho in arquivos:
        carregar_arquivo(con, caminho)

    con.close()

    print("\nCarga de amostra concluída.")


if __name__ == "__main__":
    main()