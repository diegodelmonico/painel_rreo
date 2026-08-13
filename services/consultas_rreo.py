from pathlib import Path
from collections import Counter
import re
import unicodedata

import duckdb


BASE_DIR = Path(__file__).resolve().parents[1]
DB_PATH = BASE_DIR / "data" / "database" / "financas.duckdb"
QUERY_DB_PATH = BASE_DIR / "data" / "database" / "painel_consulta.duckdb"
PARQUET_DIR = BASE_DIR / "data" / "processed" / "rreo_parquet"

VISOES = {
    "receitas": {
        "anexo": "RREO-Anexo 01",
        "titulo": "Receitas Orçamentárias",
    },
    "despesas": {
        "anexo": "RREO-Anexo 01",
        "titulo": "Despesas Orçamentárias",
    },
    "funcao": {
        "anexo": "RREO-Anexo 02",
        "titulo": "Despesas por Função",
    },
}

TIPOS = {"orcamentaria", "intra"}

# Recorte de apresentação do painel. São funções agregadas de uso municipal
# recorrente; subfunções e linhas auxiliares continuam preservadas no core.
FUNCOES_MUNICIPAIS_PRINCIPAIS = (
    "Legislativa",
    "Administração",
    "Segurança Pública",
    "Assistência Social",
    "Previdência Social",
    "Saúde",
    "Trabalho",
    "Educação",
    "Cultura",
    "Urbanismo",
    "Habitação",
    "Saneamento",
    "Gestão Ambiental",
    "Agricultura",
    "Comércio e Serviços",
    "Transporte",
    "Desporto e Lazer",
    "Encargos Especiais",
)

CONTAS_SENTINELA = {
    "receitas": {
        "ReceitasCorrentes",
        "ReceitaTributaria",
        "TransferenciasCorrentes",
        "TotalReceitas",
    },
    "despesas": {
        "DespesasCorrentes",
        "PessoalEEncargosSociais",
        "TotalDespesas",
    },
    "funcao": set(),
}

ROTULOS_QUALIDADE = {
    "informado": "Valor informado",
    "zero_publicado": "Zero publicado",
    "sem_movimento_provavel": "Sem movimento provável",
    "conta_esperada_ausente": "Conta esperada ausente",
    "demonstrativo_nao_encontrado": "Demonstrativo não encontrado",
    "possivel_falha_coleta": "Possível falha de coleta/publicação",
    "falha_coleta_confirmada": "Falha de processamento confirmada",
    "arquivo_nao_coletado": "Arquivo não coletado",
    "valor_nao_informado": "Registro sem valor",
    "fora_vigencia_taxonomica": "Fora da vigência da taxonomia",
}

TIPO_ITEM_SQL = """
CASE
    WHEN (
        lower(COALESCE(i.cod_conta, '')) LIKE '%intra%'
        AND lower(COALESCE(i.cod_conta, '')) NOT LIKE '%excetointra%'
    ) OR (
        upper(COALESCE(i.conta_original, '')) LIKE '%(INTRA-ORÇAMENTÁRIAS)%'
        AND upper(COALESCE(i.conta_original, '')) NOT LIKE '%EXCETO%'
    ) OR (
        upper(COALESCE(i.rotulo, '')) LIKE '%INTRA-ORÇAMENTÁRIAS%'
        AND upper(COALESCE(i.rotulo, '')) NOT LIKE '%EXCETO%'
    )
    THEN 'intra'
    ELSE 'orcamentaria'
END
"""

TIPO_DADO_SQL = """
CASE
    WHEN (
        lower(COALESCE(d.cod_conta, '')) LIKE '%intra%'
        AND lower(COALESCE(d.cod_conta, '')) NOT LIKE '%excetointra%'
    ) OR (
        upper(COALESCE(d.conta, '')) LIKE '%(INTRA-ORÇAMENTÁRIAS)%'
        AND upper(COALESCE(d.conta, '')) NOT LIKE '%EXCETO%'
    ) OR (
        upper(COALESCE(d.rotulo, '')) LIKE '%INTRA-ORÇAMENTÁRIAS%'
        AND upper(COALESCE(d.rotulo, '')) NOT LIKE '%EXCETO%'
    )
    THEN 'intra'
    ELSE 'orcamentaria'
END
"""

COLUNA_RECEITA_SQL = """
(
    upper(c.nome_original) LIKE '%PREVISÃO%'
    OR upper(c.nome_original) = 'NO BIMESTRE (B)'
    OR upper(c.nome_original) = 'ATÉ O BIMESTRE (C)'
    OR upper(c.nome_original) = '% (B/A)'
    OR upper(c.nome_original) = '% (C/A)'
    OR upper(c.nome_original) = 'SALDO (A-C)'
)
"""

COLUNA_DESPESA_SQL = """
(
    upper(c.nome_original) LIKE 'DOTAÇÃO%'
    OR upper(c.nome_original) LIKE 'DESPESAS EMPENHADAS%'
    OR upper(c.nome_original) LIKE 'DESPESAS LIQUIDADAS%'
    OR upper(c.nome_original) LIKE 'DESPESAS PAGAS%'
    OR upper(c.nome_original) LIKE 'SALDO (G)%'
    OR upper(c.nome_original) LIKE 'SALDO (I)%'
)
"""


class ConsultaRreoError(Exception):
    """Erro de validação ou consistência em uma consulta local do RREO."""


def _conectar(db_path: Path | str = DB_PATH):
    caminho = Path(db_path)
    if not caminho.exists():
        raise ConsultaRreoError(f"Banco local não encontrado: {caminho}")
    return duckdb.connect(str(caminho), read_only=True)


def _conectar_catalogo(db_path: Path | str = DB_PATH):
    caminho = Path(db_path)
    if caminho.resolve() == DB_PATH.resolve() and QUERY_DB_PATH.exists():
        return _conectar(QUERY_DB_PATH)
    con = _conectar(caminho)
    con.execute(
        """
        CREATE OR REPLACE TEMP VIEW painel_disponibilidade AS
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
        FROM fato_rreo AS f
        JOIN dim_periodo AS p USING (periodo_id)
        GROUP BY f.anexo_id, f.item_id, f.coluna_id
        """
    )
    return con


def _configurar_visao(visao: str) -> dict:
    configuracao = VISOES.get(visao)
    if configuracao is None:
        raise ConsultaRreoError("Visão inválida.")
    return configuracao


def _validar_tipo(tipo: str) -> str:
    if tipo not in TIPOS:
        raise ConsultaRreoError("Tipo orçamentário inválido.")
    return tipo


def _filtro_coluna_visao(visao: str) -> str:
    if visao == "receitas":
        return COLUNA_RECEITA_SQL
    if visao == "despesas":
        return COLUNA_DESPESA_SQL
    return "TRUE"


def _filtros_catalogo(visao: str, tipo: str) -> tuple[str, list]:
    configuracao = _configurar_visao(visao)
    _validar_tipo(tipo)
    sql = f"""
        a.codigo = ?
        AND ({TIPO_ITEM_SQL}) = ?
        AND ({_filtro_coluna_visao(visao)})
    """
    if visao == "funcao":
        nomes = ", ".join(
            f"'{nome.replace(chr(39), chr(39) * 2)}'"
            for nome in FUNCOES_MUNICIPAIS_PRINCIPAIS
        )
        sql += f"""
            AND i.conta_original IN ({nomes})
            AND upper(COALESCE(i.rotulo, '')) LIKE '%TOTAL DAS DESPESAS%'
        """
    return sql, [configuracao["anexo"], tipo]


def _filtro_conta(visao: str, identificador: str) -> tuple[str, object]:
    if visao == "funcao":
        try:
            item_id = int(identificador.removeprefix("item:"))
        except (AttributeError, TypeError, ValueError) as erro:
            raise ConsultaRreoError("Função inválida.") from erro
        return "i.item_id = ?", item_id
    return "i.cod_conta = ?", identificador


def _qualificador_conta(codigo: str) -> str:
    codigo_normalizado = codigo.casefold()
    partes = []
    if "correntes" in codigo_normalizado:
        partes.append("Correntes")
    elif "decapital" in codigo_normalizado:
        partes.append("Capital")
    if "extern" in codigo_normalizado:
        partes.append("Externa")
    elif "intern" in codigo_normalizado:
        partes.append("Interna")
    if "refinanciamento" in codigo_normalizado:
        partes.append("Refinanciamento")
    if codigo_normalizado.endswith("total"):
        partes.append("Total")
    elif "intraorcamentarias" in codigo_normalizado and not partes:
        partes.append("Detalhamento")
    return " · ".join(partes) or codigo


def _adicionar_rotulos_distintos(itens: list[dict], visao: str) -> list[dict]:
    contagens = Counter(item["conta"].strip().casefold() for item in itens)
    candidatos = []
    for item in itens:
        novo = dict(item)
        if contagens[item["conta"].strip().casefold()] == 1:
            novo["rotulo"] = item["conta"]
        elif visao == "funcao":
            contexto = item.get("contexto") or "Versão da taxonomia"
            novo["rotulo"] = f"{item['conta']} · {contexto}"
        else:
            novo["rotulo"] = (
                f"{item['conta']} · {_qualificador_conta(item['codigo'])}"
            )
        candidatos.append(novo)

    repetidos = Counter(item["rotulo"].strip().casefold() for item in candidatos)
    for item in candidatos:
        if repetidos[item["rotulo"].strip().casefold()] > 1:
            item["rotulo"] += (
                f" · {item['ano_inicial']}–{item['ano_final']}"
            )
    repetidos = Counter(item["rotulo"].strip().casefold() for item in candidatos)
    for item in candidatos:
        if repetidos[item["rotulo"].strip().casefold()] > 1:
            item["rotulo"] += f" · {item['codigo']}"
        item.pop("contexto", None)
    return _enriquecer_hierarquia(candidatos, visao)


ORDEM_RREO = {
    "receitas": [
        "total receitas", "receitas exceto", "receitas correntes",
        "impostos taxas", "contribuicoes", "receita patrimonial",
        "receita agropecuaria", "receita industrial", "receita de servicos",
        "transferencias correntes", "outras receitas correntes",
        "receitas de capital", "operacoes de credito", "alienacao de bens",
        "amortizacoes de emprestimos", "transferencias de capital",
        "outras receitas de capital", "intra-orcamentarias",
    ],
    "despesas": [
        "total despesas", "despesas exceto", "despesas correntes",
        "pessoal e encargos", "juros e encargos", "outras despesas correntes",
        "despesas de capital", "investimentos", "inversoes financeiras",
        "amortizacao da divida", "reserva de contingencia", "intra-orcamentarias",
    ],
    "funcao": [],
}


def _texto_busca(valor: str | None) -> str:
    texto = unicodedata.normalize("NFKD", valor or "")
    return " ".join(
        re.sub(r"[^a-z0-9]+", " ", texto.casefold()).split()
    )


def _nivel_apresentacao(conta: str, visao: str) -> int:
    texto = (conta or "").strip()
    if visao == "funcao":
        return 1 if re.match(r"^FU\d+\s*-", texto, re.IGNORECASE) else 0
    letras = "".join(ch for ch in texto if ch.isalpha())
    if letras and letras == letras.upper():
        return 0 if any(
            termo in _texto_busca(texto)
            for termo in ("total", "receitas correntes", "receitas de capital",
                          "despesas correntes", "despesas de capital")
        ) else 1
    return 2


def _enriquecer_hierarquia(itens: list[dict], visao: str) -> list[dict]:
    """Hierarquia visual do demonstrativo; não é equivalência PCASP."""
    ordem = ORDEM_RREO.get(visao, [])
    for item in itens:
        texto = _texto_busca(f"{item.get('codigo', '')} {item.get('conta', '')}")
        grupo = len(ordem)
        for indice, termo in enumerate(ordem):
            if termo in texto:
                grupo = indice
                break
        nivel = _nivel_apresentacao(item.get("conta", ""), visao)
        item["nivel"] = nivel
        item["ordem"] = grupo
        item["rotulo_hierarquico"] = f"{'\u00a0\u00a0' * nivel}{item['rotulo']}"
    return sorted(
        itens,
        key=lambda item: (
            item["ordem"], item["nivel"], _texto_busca(item["rotulo"]),
            str(item["codigo"]),
        ),
    )


def listar_anexos(db_path: Path | str = DB_PATH) -> list[dict]:
    con = _conectar(db_path)
    try:
        registros = con.execute(
            """
            SELECT
                a.codigo,
                COALESCE(a.descricao, a.codigo) AS nome,
                COUNT(f.item_id) AS total_fatos
            FROM dim_anexo AS a
            LEFT JOIN fato_rreo AS f USING (anexo_id)
            GROUP BY a.anexo_id, a.codigo, a.descricao
            HAVING COUNT(f.item_id) > 0
            ORDER BY a.codigo
            """
        ).fetchall()
    finally:
        con.close()

    return [
        {"codigo": codigo, "nome": nome, "total_fatos": total_fatos}
        for codigo, nome, total_fatos in registros
    ]


def listar_contas(
    anexo: str,
    db_path: Path | str = DB_PATH,
) -> list[dict]:
    """Catálogo legado: mantém a API anterior disponível."""
    if not anexo:
        raise ConsultaRreoError("Informe o anexo.")

    con = _conectar(db_path)
    try:
        cursor = con.execute(
            """
            SELECT
                i.item_id,
                c.coluna_id,
                i.cod_conta,
                i.conta_original,
                COALESCE(i.rotulo, '') AS rotulo,
                c.nome_original AS coluna,
                MIN(p.ano) AS ano_inicial,
                MAX(p.ano) AS ano_final,
                COUNT(DISTINCT p.periodo_id) AS total_periodos
            FROM fato_rreo AS f
            JOIN dim_anexo AS a USING (anexo_id)
            JOIN dim_item_rreo AS i USING (item_id)
            JOIN dim_coluna_rreo AS c USING (coluna_id)
            JOIN dim_periodo AS p USING (periodo_id)
            WHERE a.codigo = ?
            GROUP BY
                i.item_id,
                c.coluna_id,
                i.cod_conta,
                i.conta_original,
                i.rotulo,
                c.nome_original
            ORDER BY i.conta_original, i.rotulo, c.nome_original
            """,
            [anexo],
        )
        nomes = [item[0] for item in cursor.description]
        registros = cursor.fetchall()
    finally:
        con.close()

    return [dict(zip(nomes, registro)) for registro in registros]


def listar_contas_painel(
    visao: str,
    tipo: str = "orcamentaria",
    db_path: Path | str = DB_PATH,
) -> list[dict]:
    filtros, parametros = _filtros_catalogo(visao, tipo)
    con = _conectar_catalogo(db_path)
    try:
        if visao == "funcao":
            registros = con.execute(
                f"""
                SELECT
                    i.item_id,
                    i.conta_original,
                    COALESCE(NULLIF(i.rotulo, ''), 'Estrutura histórica') AS contexto,
                    MIN(f.ano_inicial) AS ano_inicial,
                    MAX(f.ano_final) AS ano_final,
                    MAX(f.total_periodos) AS total_periodos
                FROM painel_disponibilidade AS f
                JOIN dim_anexo AS a USING (anexo_id)
                JOIN dim_item_rreo AS i USING (item_id)
                JOIN dim_coluna_rreo AS c USING (coluna_id)
                WHERE {filtros}
                GROUP BY i.item_id, i.conta_original, i.rotulo
                ORDER BY i.conta_original, i.item_id
                """,
                parametros,
            ).fetchall()
            return _adicionar_rotulos_distintos([
                {
                    "codigo": f"item:{item_id}",
                    "conta": conta,
                    "contexto": contexto,
                    "ano_inicial": ano_inicial,
                    "ano_final": ano_final,
                    "total_periodos": total_periodos,
                }
                for item_id, conta, contexto, ano_inicial, ano_final, total_periodos in registros
            ], visao)

        registros = con.execute(
            f"""
            SELECT
                i.cod_conta,
                arg_max(i.conta_original, f.ano_final) AS conta,
                MIN(f.ano_inicial) AS ano_inicial,
                MAX(f.ano_final) AS ano_final,
                MAX(f.total_periodos) AS total_periodos
            FROM painel_disponibilidade AS f
            JOIN dim_anexo AS a USING (anexo_id)
            JOIN dim_item_rreo AS i USING (item_id)
            JOIN dim_coluna_rreo AS c USING (coluna_id)
            WHERE {filtros}
              AND i.cod_conta IS NOT NULL
            GROUP BY i.cod_conta
            ORDER BY conta, i.cod_conta
            """,
            parametros,
        ).fetchall()
    finally:
        con.close()

    return _adicionar_rotulos_distintos([
        {
            "codigo": codigo,
            "conta": conta,
            "ano_inicial": ano_inicial,
            "ano_final": ano_final,
            "total_periodos": total_periodos,
        }
        for codigo, conta, ano_inicial, ano_final, total_periodos in registros
    ], visao)


def listar_colunas_painel(
    visao: str,
    tipo: str = "orcamentaria",
    codigo_conta: str | None = None,
    db_path: Path | str = DB_PATH,
) -> list[dict]:
    filtros, parametros = _filtros_catalogo(visao, tipo)
    filtro_conta = ""
    if codigo_conta:
        predicado_conta, valor_conta = _filtro_conta(visao, codigo_conta)
        filtro_conta = f" AND {predicado_conta}"
        parametros.append(valor_conta)

    con = _conectar_catalogo(db_path)
    try:
        registros = con.execute(
            f"""
            SELECT
                c.coluna_id,
                c.nome_original,
                MIN(f.ano_inicial) AS ano_inicial,
                MAX(f.ano_final) AS ano_final
            FROM painel_disponibilidade AS f
            JOIN dim_anexo AS a USING (anexo_id)
            JOIN dim_item_rreo AS i USING (item_id)
            JOIN dim_coluna_rreo AS c USING (coluna_id)
            WHERE {filtros}{filtro_conta}
            GROUP BY c.coluna_id, c.nome_original
            ORDER BY c.nome_original
            """,
            parametros,
        ).fetchall()
    finally:
        con.close()

    return [
        {
            "id": coluna_id,
            "nome": nome,
            "ano_inicial": ano_inicial,
            "ano_final": ano_final,
        }
        for coluna_id, nome, ano_inicial, ano_final in registros
    ]


def listar_ufs(db_path: Path | str = DB_PATH) -> list[str]:
    con = _conectar_catalogo(db_path)
    try:
        return [linha[0] for linha in con.execute(
            "SELECT DISTINCT uf FROM dim_municipio WHERE uf IS NOT NULL ORDER BY uf"
        ).fetchall()]
    finally:
        con.close()


def listar_municipios(
    db_path: Path | str = DB_PATH,
    uf: str | None = None,
) -> list[dict]:
    con = _conectar_catalogo(db_path)
    try:
        filtro = "WHERE uf = ?" if uf else ""
        parametros = [uf.upper()] if uf else []
        registros = con.execute(
            f"""
            SELECT codigo_ibge, nome, uf
            FROM dim_municipio
            {filtro}
            ORDER BY nome, uf, codigo_ibge
            """,
            parametros,
        ).fetchall()
    finally:
        con.close()

    return [
        {"codigo_ibge": codigo, "nome": nome, "uf": uf}
        for codigo, nome, uf in registros
    ]


def listar_limites_periodos(
    visao: str,
    tipo: str = "orcamentaria",
    codigo_conta: str | None = None,
    coluna_id: int | None = None,
    db_path: Path | str = DB_PATH,
) -> dict:
    filtros, parametros = _filtros_catalogo(visao, tipo)
    if codigo_conta:
        predicado_conta, valor_conta = _filtro_conta(visao, codigo_conta)
        filtros += f" AND {predicado_conta}"
        parametros.append(valor_conta)
    if coluna_id is not None:
        filtros += " AND c.coluna_id = ?"
        parametros.append(coluna_id)

    con = _conectar_catalogo(db_path)
    try:
        limites = con.execute(
            f"""
            SELECT
                MIN(f.ano_inicial), MAX(f.ano_final),
                MIN(f.ano_anual_inicial), MAX(f.ano_anual_final),
                arg_min(f.primeiro_bimestre, f.ano_inicial * 10 + f.primeiro_bimestre),
                arg_max(f.ultimo_bimestre, f.ano_final * 10 + f.ultimo_bimestre)
            FROM painel_disponibilidade AS f
            JOIN dim_anexo AS a USING (anexo_id)
            JOIN dim_item_rreo AS i USING (item_id)
            JOIN dim_coluna_rreo AS c USING (coluna_id)
            WHERE {filtros}
            """,
            parametros,
        ).fetchone()
    finally:
        con.close()

    (
        ano_inicial,
        ano_final,
        ano_anual_inicial,
        ano_anual_final,
        primeiro_bimestre,
        ultimo_bimestre,
    ) = limites
    return {
        "ano_inicial": ano_inicial,
        "ano_final": ano_final,
        "ano_anual_inicial": ano_anual_inicial,
        "ano_anual_final": ano_anual_final,
        "primeiro_bimestre": primeiro_bimestre,
        "ultimo_bimestre": ultimo_bimestre,
    }


def _montar_periodos(
    periodicidade: str,
    ano_inicial: int,
    ano_final: int,
    bimestre_inicial: int = 1,
    bimestre_final: int = 6,
) -> list[dict]:
    if ano_inicial > ano_final:
        raise ConsultaRreoError("O período inicial não pode superar o final.")

    if periodicidade == "anual":
        return [
            {
                "id": str(ano),
                "ano": ano,
                "bimestre": 6,
                "rotulo": str(ano),
            }
            for ano in range(ano_inicial, ano_final + 1)
        ]

    if periodicidade != "bimestral":
        raise ConsultaRreoError("Periodicidade inválida.")
    if not 1 <= bimestre_inicial <= 6 or not 1 <= bimestre_final <= 6:
        raise ConsultaRreoError("Bimestres devem estar entre 1 e 6.")

    indice_inicial = ano_inicial * 10 + bimestre_inicial
    indice_final = ano_final * 10 + bimestre_final
    if indice_inicial > indice_final:
        raise ConsultaRreoError("O período inicial não pode superar o final.")

    periodos = []
    for ano in range(ano_inicial, ano_final + 1):
        inicio = bimestre_inicial if ano == ano_inicial else 1
        fim = bimestre_final if ano == ano_final else 6
        for bimestre in range(inicio, fim + 1):
            periodos.append(
                {
                    "id": f"{ano}-{bimestre}",
                    "ano": ano,
                    "bimestre": bimestre,
                    "rotulo": f"{bimestre}B {ano}",
                }
            )
    return periodos


def _parquets_consulta(visao: str, ano_inicial: int, ano_final: int) -> list[str]:
    anexo = 2 if visao == "funcao" else 1
    arquivos = [
        PARQUET_DIR / str(ano) / f"anexo_{anexo:02d}.parquet"
        for ano in range(ano_inicial, ano_final + 1)
    ]
    return [str(arquivo) for arquivo in arquivos if arquivo.exists()]


def _classificar_ausencia(
    *,
    estado_arquivo: str | None,
    conta_sentinela: bool,
    dentro_vigencia: bool = True,
) -> str:
    if not dentro_vigencia:
        return "fora_vigencia_taxonomica"
    if estado_arquivo == "publicado":
        return "conta_esperada_ausente" if conta_sentinela else "sem_movimento_provavel"
    if estado_arquivo in {
        "possivel_falha_coleta",
        "falha_coleta_confirmada",
        "demonstrativo_nao_encontrado",
    }:
        return estado_arquivo
    return "arquivo_nao_coletado"


def _resumir_qualidade(linhas: list[dict]) -> dict:
    contagens = Counter()
    for linha in linhas:
        contagens.update(linha.get("qualidade", {}).values())
    return {
        "contagens": dict(contagens),
        "rotulos": ROTULOS_QUALIDADE,
        "total_celulas": sum(contagens.values()),
    }


def _consultar_matriz_parquet(
    *,
    visao: str,
    tipo: str,
    escopo: str,
    coluna_id: int,
    periodicidade: str,
    ano_inicial: int,
    ano_final: int,
    codigo_conta: str | None,
    codigo_ibge: int | None,
    bimestre_inicial: int,
    bimestre_final: int,
    periodos: list[dict],
) -> dict:
    arquivos = _parquets_consulta(visao, ano_inicial, ano_final)
    if len(arquivos) != ano_final - ano_inicial + 1:
        raise ConsultaRreoError("A camada Parquet não cobre todo o período solicitado.")

    catalogo = _conectar(QUERY_DB_PATH)
    try:
        coluna = catalogo.execute(
            "SELECT nome_original FROM dim_coluna_rreo WHERE coluna_id = ?",
            [coluna_id],
        ).fetchone()
        if coluna is None:
            raise ConsultaRreoError("Coluna não encontrada.")

        filtros_catalogo, parametros_catalogo = _filtros_catalogo(visao, tipo)
        parametros_linhas = [*parametros_catalogo, coluna_id]
        anexo_id = catalogo.execute(
            "SELECT anexo_id FROM dim_anexo WHERE codigo = ?",
            [_configurar_visao(visao)["anexo"]],
        ).fetchone()[0]
        if escopo == "municipios":
            linhas_base = catalogo.execute(
                "SELECT codigo_ibge, nome, uf FROM dim_municipio "
                "ORDER BY nome, uf, codigo_ibge"
            ).fetchall()
        elif visao == "funcao":
            linhas_base = catalogo.execute(
                f"""
                SELECT i.item_id, i.conta_original
                FROM painel_disponibilidade AS f
                JOIN dim_anexo AS a USING (anexo_id)
                JOIN dim_item_rreo AS i USING (item_id)
                JOIN dim_coluna_rreo AS c USING (coluna_id)
                WHERE {filtros_catalogo} AND c.coluna_id = ?
                GROUP BY i.item_id, i.conta_original
                ORDER BY i.conta_original, i.item_id
                """,
                parametros_linhas,
            ).fetchall()
        else:
            linhas_base = catalogo.execute(
                f"""
                SELECT i.cod_conta, arg_max(i.conta_original, f.ano_final) AS conta
                FROM painel_disponibilidade AS f
                JOIN dim_anexo AS a USING (anexo_id)
                JOIN dim_item_rreo AS i USING (item_id)
                JOIN dim_coluna_rreo AS c USING (coluna_id)
                WHERE {filtros_catalogo}
                  AND c.coluna_id = ?
                  AND i.cod_conta IS NOT NULL
                GROUP BY i.cod_conta
                ORDER BY conta, i.cod_conta
                """,
                parametros_linhas,
            ).fetchall()

        if escopo == "municipios":
            if visao == "funcao":
                item_selecionado = int(str(codigo_conta).removeprefix("item:"))
                vigencia_row = catalogo.execute(
                    """
                    SELECT min(ano_inicial), max(ano_final)
                    FROM painel_disponibilidade
                    WHERE item_id = ? AND coluna_id = ?
                    """,
                    [item_selecionado, coluna_id],
                ).fetchone()
            else:
                vigencia_row = catalogo.execute(
                    """
                    SELECT min(f.ano_inicial), max(f.ano_final)
                    FROM painel_disponibilidade AS f
                    JOIN dim_item_rreo AS i USING (item_id)
                    WHERE i.cod_conta = ? AND f.coluna_id = ?
                    """,
                    [codigo_conta, coluna_id],
                ).fetchone()
            vigencia_selecionada = vigencia_row if vigencia_row and vigencia_row[0] else None
            vigencias_linhas = {}
        elif visao == "funcao":
            vigencias_linhas = {
                str(item_id): (inicio, fim)
                for item_id, inicio, fim in catalogo.execute(
                    """
                    SELECT item_id, min(ano_inicial), max(ano_final)
                    FROM painel_disponibilidade
                    WHERE coluna_id = ?
                    GROUP BY item_id
                    """,
                    [coluna_id],
                ).fetchall()
            }
            vigencia_selecionada = None
        else:
            vigencias_linhas = {
                str(codigo): (inicio, fim)
                for codigo, inicio, fim in catalogo.execute(
                    """
                    SELECT i.cod_conta, min(f.ano_inicial), max(f.ano_final)
                    FROM painel_disponibilidade AS f
                    JOIN dim_item_rreo AS i USING (item_id)
                    WHERE f.coluna_id = ? AND i.cod_conta IS NOT NULL
                    GROUP BY i.cod_conta
                    """,
                    [coluna_id],
                ).fetchall()
            }
            vigencia_selecionada = None

        parametros_cobertura: list = [anexo_id, ano_inicial, ano_final]
        filtro_municipio_cobertura = ""
        if escopo == "municipio":
            filtro_municipio_cobertura = " AND codigo_ibge = ?"
            parametros_cobertura.append(codigo_ibge)
        cobertura = {
            (codigo, ano, bimestre): estado
            for codigo, ano, bimestre, estado in catalogo.execute(
                f"""
                SELECT codigo_ibge, ano, bimestre, estado_qualidade
                FROM painel_cobertura_arquivo
                WHERE anexo_id = ? AND ano BETWEEN ? AND ?
                {filtro_municipio_cobertura}
                """,
                parametros_cobertura,
            ).fetchall()
        }

        municipio_selecionado = None
        if codigo_ibge is not None:
            municipio_selecionado = catalogo.execute(
                "SELECT nome, uf FROM dim_municipio WHERE codigo_ibge = ?",
                [codigo_ibge],
            ).fetchone()
            if municipio_selecionado is None:
                raise ConsultaRreoError("Município não encontrado.")
    finally:
        catalogo.close()

    filtros = ["d.coluna = ?", f"({TIPO_DADO_SQL}) = ?"]
    parametros: list = [arquivos, coluna[0], tipo]
    if periodicidade == "anual":
        filtros.append("d.periodo = 6")
    else:
        filtros.append("(d.exercicio * 10 + d.periodo) BETWEEN ? AND ?")
        parametros.extend(
            [ano_inicial * 10 + bimestre_inicial, ano_final * 10 + bimestre_final]
        )
    if escopo == "municipios":
        if visao == "funcao":
            filtros.append("i.item_id = ?")
            parametros.append(int(str(codigo_conta).removeprefix("item:")))
        else:
            filtros.append("d.cod_conta = ?")
            parametros.append(codigo_conta)
    else:
        filtros.append("d.cod_ibge = ?")
        parametros.append(codigo_ibge)

    consulta = duckdb.connect()
    try:
        consulta_sql = str(QUERY_DB_PATH).replace("'", "''")
        consulta.execute(f"ATTACH '{consulta_sql}' AS cat (READ_ONLY)")
        valores = consulta.execute(
            f"""
            SELECT
                d.cod_ibge,
                i.item_id,
                d.cod_conta,
                d.conta,
                d.exercicio,
                d.periodo,
                d.valor
            FROM read_parquet(?) AS d
            JOIN cat.dim_anexo AS a ON a.codigo = d.anexo
            JOIN cat.dim_item_rreo AS i
              ON i.anexo_id = a.anexo_id
             AND i.rotulo IS NOT DISTINCT FROM d.rotulo
             AND i.cod_conta IS NOT DISTINCT FROM d.cod_conta
             AND i.conta_original IS NOT DISTINCT FROM d.conta
            WHERE {' AND '.join(filtros)}
            """,
            parametros,
        ).fetchall()
    finally:
        consulta.close()

    valores_por_linha: dict[str, dict[str, float | None]] = {}
    descricoes: dict[str, str] = {}
    vistos: set[tuple[str, int, int]] = set()
    for municipio, item_id, codigo, conta, ano, bimestre, valor in valores:
        chave_linha = (
            str(municipio)
            if escopo == "municipios"
            else str(item_id if visao == "funcao" else codigo)
        )
        chave_grao = (chave_linha, ano, bimestre)
        if chave_grao in vistos:
            raise ConsultaRreoError(
                "A seleção possui mais de um valor para a mesma linha e período; "
                "a consulta foi interrompida para evitar dupla contagem."
            )
        vistos.add(chave_grao)
        chave_periodo = str(ano) if periodicidade == "anual" else f"{ano}-{bimestre}"
        valores_por_linha.setdefault(chave_linha, {})[chave_periodo] = valor
        if codigo:
            descricoes[str(codigo)] = conta

    if escopo == "municipios":
        linhas = [
            {
                "id": str(codigo),
                "rotulo": f"{nome} - {uf}",
                "codigo_ibge": codigo,
                "valores": valores_por_linha.get(str(codigo), {}),
            }
            for codigo, nome, uf in linhas_base
        ]
        conta_selecionada = next(
            (
                item["conta"]
                for item in listar_contas_painel(visao, tipo)
                if item["codigo"] == codigo_conta
            ),
            codigo_conta,
        )
    else:
        catalogo_contas = {
            str(item["codigo"]).removeprefix("item:"): item
            for item in listar_contas_painel(visao, tipo)
        }
        linhas = [
            {
                "id": str(codigo),
                "rotulo": catalogo_contas.get(str(codigo), {}).get(
                    "rotulo", descricoes.get(str(codigo), conta)
                ),
                "codigo_conta": codigo,
                "nivel": catalogo_contas.get(str(codigo), {}).get("nivel", 0),
                "ordem": catalogo_contas.get(str(codigo), {}).get("ordem", 999),
                "valores": valores_por_linha.get(str(codigo), {}),
            }
            for codigo, conta in linhas_base
        ]
        linhas.sort(
            key=lambda linha: (
                linha["ordem"], linha["nivel"], _texto_busca(linha["rotulo"]),
                linha["id"],
            )
        )
        conta_selecionada = None

    for linha in linhas:
        qualidade = {}
        municipio_linha = (
            linha["codigo_ibge"] if escopo == "municipios" else codigo_ibge
        )
        if escopo == "municipios":
            vigencia = vigencia_selecionada
            conta_sentinela = (
                tipo == "orcamentaria"
                and visao != "funcao"
                and codigo_conta in CONTAS_SENTINELA[visao]
            )
        else:
            vigencia = vigencias_linhas.get(linha["id"])
            conta_sentinela = (
                tipo == "orcamentaria"
                and visao != "funcao"
                and linha.get("codigo_conta") in CONTAS_SENTINELA[visao]
            )

        for periodo in periodos:
            chave_periodo = periodo["id"]
            if chave_periodo in linha["valores"]:
                valor = linha["valores"][chave_periodo]
                if valor is None:
                    estado = "valor_nao_informado"
                elif float(valor) == 0:
                    estado = "zero_publicado"
                else:
                    estado = "informado"
            else:
                dentro_vigencia = (
                    vigencia is None
                    or vigencia[0] <= periodo["ano"] <= vigencia[1]
                )
                estado = _classificar_ausencia(
                    estado_arquivo=cobertura.get(
                        (municipio_linha, periodo["ano"], periodo["bimestre"])
                    ),
                    conta_sentinela=conta_sentinela,
                    dentro_vigencia=dentro_vigencia,
                )
            qualidade[chave_periodo] = estado
        linha["qualidade"] = qualidade

    configuracao = _configurar_visao(visao)
    return {
        "visao": visao,
        "titulo": configuracao["titulo"],
        "tipo": tipo,
        "escopo": escopo,
        "periodicidade": periodicidade,
        "coluna": {"id": coluna_id, "nome": coluna[0]},
        "conta": conta_selecionada,
        "municipio": (
            None
            if municipio_selecionado is None
            else {
                "codigo_ibge": codigo_ibge,
                "nome": municipio_selecionado[0],
                "uf": municipio_selecionado[1],
            }
        ),
        "titulo_linha": "Municípios" if escopo == "municipios" else "Contas",
        "periodos": periodos,
        "linhas": linhas,
        "total_linhas": len(linhas),
        "qualidade": _resumir_qualidade(linhas),
    }


def consultar_matriz_painel(
    *,
    visao: str,
    tipo: str,
    escopo: str,
    coluna_id: int,
    periodicidade: str,
    ano_inicial: int,
    ano_final: int,
    codigo_conta: str | None = None,
    codigo_ibge: int | None = None,
    bimestre_inicial: int = 1,
    bimestre_final: int = 6,
    db_path: Path | str = DB_PATH,
) -> dict:
    configuracao = _configurar_visao(visao)
    _validar_tipo(tipo)
    if escopo not in {"municipios", "municipio"}:
        raise ConsultaRreoError("Escopo inválido.")
    if escopo == "municipios" and not codigo_conta:
        raise ConsultaRreoError("Selecione uma conta.")
    if escopo == "municipio" and codigo_ibge is None:
        raise ConsultaRreoError("Selecione um município.")

    periodos = _montar_periodos(
        periodicidade,
        ano_inicial,
        ano_final,
        bimestre_inicial,
        bimestre_final,
    )

    if Path(db_path).resolve() == DB_PATH.resolve() and QUERY_DB_PATH.exists():
        return _consultar_matriz_parquet(
            visao=visao,
            tipo=tipo,
            escopo=escopo,
            coluna_id=coluna_id,
            periodicidade=periodicidade,
            ano_inicial=ano_inicial,
            ano_final=ano_final,
            codigo_conta=codigo_conta,
            codigo_ibge=codigo_ibge,
            bimestre_inicial=bimestre_inicial,
            bimestre_final=bimestre_final,
            periodos=periodos,
        )

    filtros, parametros = _filtros_catalogo(visao, tipo)
    filtros += " AND c.coluna_id = ? AND p.ano BETWEEN ? AND ?"
    parametros.extend([coluna_id, ano_inicial, ano_final])
    if periodicidade == "anual":
        filtros += " AND p.bimestre = 6"
    else:
        filtros += " AND (p.ano * 10 + p.bimestre) BETWEEN ? AND ?"
        parametros.extend(
            [
                ano_inicial * 10 + bimestre_inicial,
                ano_final * 10 + bimestre_final,
            ]
        )

    if escopo == "municipios":
        predicado_conta, valor_conta = _filtro_conta(visao, codigo_conta)
        filtros += f" AND {predicado_conta}"
        parametros.append(valor_conta)
    else:
        filtros += " AND m.codigo_ibge = ?"
        parametros.append(codigo_ibge)

    con = _conectar(db_path)
    try:
        coluna = con.execute(
            """
            SELECT nome_original
            FROM dim_coluna_rreo
            WHERE coluna_id = ?
            """,
            [coluna_id],
        ).fetchone()
        if coluna is None:
            raise ConsultaRreoError("Coluna não encontrada.")

        conta_selecionada = None
        if escopo == "municipios":
            predicado_conta, valor_conta = _filtro_conta(visao, codigo_conta)
            conta_row = con.execute(
                f"""
                SELECT arg_max(i.conta_original, p.ano * 10 + p.bimestre)
                FROM fato_rreo AS f
                JOIN dim_item_rreo AS i USING (item_id)
                JOIN dim_periodo AS p USING (periodo_id)
                WHERE {predicado_conta}
                """,
                [valor_conta],
            ).fetchone()
            conta_selecionada = conta_row[0] if conta_row and conta_row[0] else codigo_conta

        chave_linha_sql = "CAST(m.municipio_id AS VARCHAR)"
        if escopo == "municipio":
            chave_linha_sql = (
                "CAST(i.item_id AS VARCHAR)" if visao == "funcao" else "i.cod_conta"
            )

        duplicatas = con.execute(
            f"""
            SELECT COUNT(*)
            FROM (
                SELECT
                    {chave_linha_sql} AS linha,
                    p.ano,
                    p.bimestre,
                    COUNT(*) AS quantidade
                FROM fato_rreo AS f
                JOIN dim_anexo AS a USING (anexo_id)
                JOIN dim_item_rreo AS i USING (item_id)
                JOIN dim_coluna_rreo AS c USING (coluna_id)
                JOIN dim_periodo AS p USING (periodo_id)
                JOIN dim_municipio AS m USING (municipio_id)
                WHERE {filtros}
                GROUP BY linha, p.ano, p.bimestre
                HAVING COUNT(*) > 1
            )
            """,
            parametros,
        ).fetchone()[0]
        if duplicatas:
            raise ConsultaRreoError(
                "A seleção possui mais de um valor para a mesma linha e período; "
                "a consulta foi interrompida para evitar dupla contagem."
            )

        valores = con.execute(
            f"""
            SELECT
                m.codigo_ibge,
                i.item_id,
                i.cod_conta,
                i.conta_original,
                p.ano,
                p.bimestre,
                f.valor
            FROM fato_rreo AS f
            JOIN dim_anexo AS a USING (anexo_id)
            JOIN dim_item_rreo AS i USING (item_id)
            JOIN dim_coluna_rreo AS c USING (coluna_id)
            JOIN dim_periodo AS p USING (periodo_id)
            JOIN dim_municipio AS m USING (municipio_id)
            WHERE {filtros}
            """,
            parametros,
        ).fetchall()

        if escopo == "municipios":
            linhas_base = con.execute(
                """
                SELECT codigo_ibge, nome, uf
                FROM dim_municipio
                ORDER BY nome, uf, codigo_ibge
                """
            ).fetchall()
        else:
            filtros_linhas, parametros_linhas = _filtros_catalogo(visao, tipo)
            parametros_linhas.append(coluna_id)
            if visao == "funcao":
                linhas_base = con.execute(
                    f"""
                    SELECT i.item_id, i.conta_original
                    FROM fato_rreo AS f
                    JOIN dim_anexo AS a USING (anexo_id)
                    JOIN dim_item_rreo AS i USING (item_id)
                    JOIN dim_coluna_rreo AS c USING (coluna_id)
                    JOIN dim_periodo AS p USING (periodo_id)
                    WHERE {filtros_linhas} AND c.coluna_id = ?
                    GROUP BY i.item_id, i.conta_original
                    ORDER BY i.conta_original, i.item_id
                    """,
                    parametros_linhas,
                ).fetchall()
            else:
                linhas_base = con.execute(
                    f"""
                    SELECT
                        i.cod_conta,
                        arg_max(i.conta_original, p.ano * 10 + p.bimestre) AS conta
                    FROM fato_rreo AS f
                    JOIN dim_anexo AS a USING (anexo_id)
                    JOIN dim_item_rreo AS i USING (item_id)
                    JOIN dim_coluna_rreo AS c USING (coluna_id)
                    JOIN dim_periodo AS p USING (periodo_id)
                    WHERE {filtros_linhas}
                      AND c.coluna_id = ?
                      AND i.cod_conta IS NOT NULL
                    GROUP BY i.cod_conta
                    ORDER BY conta, i.cod_conta
                    """,
                    parametros_linhas,
                ).fetchall()

        municipio_selecionado = None
        if codigo_ibge is not None:
            municipio_selecionado = con.execute(
                """
                SELECT nome, uf FROM dim_municipio WHERE codigo_ibge = ?
                """,
                [codigo_ibge],
            ).fetchone()
            if municipio_selecionado is None:
                raise ConsultaRreoError("Município não encontrado.")
    finally:
        con.close()

    valores_por_linha: dict[str, dict[str, float | None]] = {}
    descricoes: dict[str, str] = {}
    for municipio, item_id, codigo, conta, ano, bimestre, valor in valores:
        if escopo == "municipios":
            chave_linha = str(municipio)
        elif visao == "funcao":
            chave_linha = str(item_id)
        else:
            chave_linha = str(codigo)
        chave_periodo = str(ano) if periodicidade == "anual" else f"{ano}-{bimestre}"
        valores_por_linha.setdefault(chave_linha, {})[chave_periodo] = valor
        if codigo:
            descricoes[str(codigo)] = conta

    if escopo == "municipios":
        linhas = [
            {
                "id": str(codigo),
                "rotulo": f"{nome} - {uf}",
                "codigo_ibge": codigo,
                "valores": valores_por_linha.get(str(codigo), {}),
            }
            for codigo, nome, uf in linhas_base
        ]
    else:
        linhas = [
            {
                "id": str(codigo),
                "rotulo": descricoes.get(str(codigo), conta),
                "codigo_conta": codigo,
                "valores": valores_por_linha.get(str(codigo), {}),
            }
            for codigo, conta in linhas_base
        ]
        conta_selecionada = None

    titulo_linha = "Municípios" if escopo == "municipios" else "Contas"
    return {
        "visao": visao,
        "titulo": configuracao["titulo"],
        "tipo": tipo,
        "escopo": escopo,
        "periodicidade": periodicidade,
        "coluna": {"id": coluna_id, "nome": coluna[0]},
        "conta": conta_selecionada,
        "municipio": (
            None
            if municipio_selecionado is None
            else {
                "codigo_ibge": codigo_ibge,
                "nome": municipio_selecionado[0],
                "uf": municipio_selecionado[1],
            }
        ),
        "titulo_linha": titulo_linha,
        "periodos": periodos,
        "linhas": linhas,
        "total_linhas": len(linhas),
    }


def consultar_matriz(
    *,
    anexo: str,
    item_id: int,
    coluna_id: int,
    uf: str | None = None,
    ano_inicial: int | None = None,
    ano_final: int | None = None,
    bimestres: list[int] | None = None,
    db_path: Path | str = DB_PATH,
) -> dict:
    """Consulta legada por item_id, mantida para compatibilidade."""
    if not anexo:
        raise ConsultaRreoError("Informe o anexo.")
    if ano_inicial is not None and ano_final is not None and ano_inicial > ano_final:
        raise ConsultaRreoError("O ano inicial não pode superar o ano final.")

    bimestres_normalizados = sorted(set(bimestres or []))
    if any(bimestre < 1 or bimestre > 6 for bimestre in bimestres_normalizados):
        raise ConsultaRreoError("Bimestres devem estar entre 1 e 6.")

    filtros = ["a.codigo = ?", "f.item_id = ?", "f.coluna_id = ?"]
    parametros: list = [anexo, item_id, coluna_id]
    if ano_inicial is not None:
        filtros.append("p.ano >= ?")
        parametros.append(ano_inicial)
    if ano_final is not None:
        filtros.append("p.ano <= ?")
        parametros.append(ano_final)
    if bimestres_normalizados:
        marcadores = ", ".join("?" for _ in bimestres_normalizados)
        filtros.append(f"p.bimestre IN ({marcadores})")
        parametros.extend(bimestres_normalizados)

    clausula_filtros = " AND ".join(filtros)
    uf_normalizada = uf.strip().upper() if uf else None
    con = _conectar(db_path)
    try:
        selecao = con.execute(
            """
            SELECT i.cod_conta, i.conta_original, COALESCE(i.rotulo, ''), c.nome_original
            FROM dim_item_rreo AS i
            JOIN dim_anexo AS a USING (anexo_id)
            JOIN dim_coluna_rreo AS c ON c.coluna_id = ? AND c.anexo_id = a.anexo_id
            WHERE a.codigo = ? AND i.item_id = ?
            """,
            [coluna_id, anexo, item_id],
        ).fetchone()
        if selecao is None:
            raise ConsultaRreoError("A conta e a coluna não pertencem ao anexo informado.")

        duplicatas = con.execute(
            f"""
            SELECT COUNT(*) FROM (
                SELECT f.municipio_id, f.periodo_id, COUNT(*) AS quantidade
                FROM fato_rreo AS f
                JOIN dim_anexo AS a USING (anexo_id)
                JOIN dim_periodo AS p USING (periodo_id)
                WHERE {clausula_filtros}
                GROUP BY f.municipio_id, f.periodo_id
                HAVING COUNT(*) > 1
            )
            """,
            parametros,
        ).fetchone()[0]
        if duplicatas:
            raise ConsultaRreoError(
                "A seleção possui mais de um valor por município e período; "
                "a consulta foi interrompida para evitar dupla contagem."
            )

        periodos = con.execute(
            f"""
            SELECT DISTINCT p.periodo_id, p.ano, p.bimestre, p.periodicidade
            FROM fato_rreo AS f
            JOIN dim_anexo AS a USING (anexo_id)
            JOIN dim_periodo AS p USING (periodo_id)
            WHERE {clausula_filtros}
            ORDER BY p.ano, p.bimestre, p.periodicidade
            """,
            parametros,
        ).fetchall()

        filtro_uf_sql = "WHERE uf = ?" if uf_normalizada else ""
        municipios = con.execute(
            f"""
            SELECT municipio_id, codigo_ibge, nome, uf
            FROM dim_municipio {filtro_uf_sql}
            ORDER BY uf, nome, codigo_ibge
            """,
            [uf_normalizada] if uf_normalizada else [],
        ).fetchall()

        valores_parametros = list(parametros)
        filtro_valores_uf = ""
        if uf_normalizada:
            filtro_valores_uf = " AND m.uf = ?"
            valores_parametros.append(uf_normalizada)
        valores = con.execute(
            f"""
            SELECT f.municipio_id, f.periodo_id, f.valor
            FROM fato_rreo AS f
            JOIN dim_anexo AS a USING (anexo_id)
            JOIN dim_periodo AS p USING (periodo_id)
            JOIN dim_municipio AS m USING (municipio_id)
            WHERE {clausula_filtros}{filtro_valores_uf}
            """,
            valores_parametros,
        ).fetchall()
    finally:
        con.close()

    periodos_api = [
        {
            "id": str(periodo_id),
            "ano": ano,
            "bimestre": bimestre,
            "periodicidade": periodicidade,
            "rotulo": f"{ano} · {bimestre}º bim",
        }
        for periodo_id, ano, bimestre, periodicidade in periodos
    ]
    valores_por_municipio: dict[int, dict[str, float | None]] = {}
    for municipio_id, periodo_id, valor in valores:
        valores_por_municipio.setdefault(municipio_id, {})[str(periodo_id)] = valor

    linhas = [
        {
            "codigo_ibge": codigo_ibge,
            "municipio": nome,
            "uf": municipio_uf,
            "valores": valores_por_municipio.get(municipio_id, {}),
        }
        for municipio_id, codigo_ibge, nome, municipio_uf in municipios
    ]
    cod_conta, conta, rotulo, coluna = selecao
    return {
        "selecao": {
            "anexo": anexo,
            "item_id": item_id,
            "coluna_id": coluna_id,
            "cod_conta": cod_conta,
            "conta": conta,
            "rotulo": rotulo,
            "coluna": coluna,
        },
        "periodos": periodos_api,
        "linhas": linhas,
        "total_municipios": len(linhas),
    }
