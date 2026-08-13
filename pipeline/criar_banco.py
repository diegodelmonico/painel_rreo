from pathlib import Path

import duckdb


BASE_DIR = Path(__file__).resolve().parents[1]
DB_PATH = BASE_DIR / "data" / "database" / "financas.duckdb"
SCHEMA_PATH = BASE_DIR / "data" / "database" / "schema.sql"
MIGRACAO_OFICIAL_PATH = (
    BASE_DIR / "data" / "database" / "schema_oficial.sql"
)


def ler_sql(caminho: Path) -> str:
    return caminho.read_text(encoding="utf-8")


def criar_banco(
    db_path: Path | str = DB_PATH,
    aplicar_migracao_oficial: bool = True,
) -> Path:
    """Cria ou atualiza um DuckDB usando os arquivos SQL versionados."""

    caminho_banco = Path(db_path)
    caminho_banco.parent.mkdir(parents=True, exist_ok=True)

    schema_sql = ler_sql(SCHEMA_PATH)
    migracao_sql = None

    if aplicar_migracao_oficial:
        migracao_sql = ler_sql(MIGRACAO_OFICIAL_PATH)

    con = duckdb.connect(str(caminho_banco))

    try:
        con.execute("BEGIN TRANSACTION")
        con.execute(schema_sql)

        if migracao_sql:
            con.execute(migracao_sql)

        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    finally:
        con.close()

    print("Banco criado ou atualizado com sucesso em:")
    print(caminho_banco)

    return caminho_banco


if __name__ == "__main__":
    criar_banco()
