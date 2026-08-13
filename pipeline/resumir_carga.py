from pathlib import Path

import duckdb


db = Path(__file__).resolve().parents[1] / "data" / "database" / "financas.duckdb"
con = duckdb.connect(str(db), read_only=True)
print("FATOS", con.execute("SELECT count(*) FROM fato_rreo").fetchone()[0])
print("ARQUIVOS", con.execute("SELECT count(*) FROM etl_arquivos").fetchone()[0])
print(
    "FATOS_SEM_ARQUIVO",
    con.execute("SELECT count(*) FROM fato_rreo WHERE arquivo_id IS NULL").fetchone()[0],
)
print(
    "ARQUIVOS_AMOSTRA",
    con.execute(
        "SELECT count(*) FROM etl_arquivos WHERE caminho_arquivo LIKE '%processed%amostra%'"
    ).fetchone()[0],
)
for linha in con.execute(
    """
    SELECT ano, anexo, count(*) arquivos,
           count(*) FILTER (WHERE status_processamento = 'sucesso') sucesso,
           count(*) FILTER (WHERE status_processamento = 'vazio') vazio,
           sum(total_registros) registros
    FROM etl_arquivos
    GROUP BY ano, anexo
    ORDER BY ano, anexo
    """
).fetchall():
    print(*linha)
con.close()
