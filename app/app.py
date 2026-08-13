import hashlib
import json
import os
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from flask import (
    Flask,
    jsonify,
    render_template,
    request,
    send_file,
)

from config import (
    ANO_INICIAL,
    MAX_WORKERS,
    PERIODO_ANUAL,
)

from services.siconfi import (
    SiconfiClient,
    SiconfiError,
)
from services.consultas_rreo import (
    ConsultaRreoError,
    consultar_matriz,
    consultar_matriz_painel,
    listar_anexos as listar_anexos_locais,
    listar_contas as listar_contas_locais,
    listar_colunas_painel,
    listar_contas_painel,
    listar_limites_periodos,
    listar_municipios,
    listar_ufs,
)


app = Flask(__name__)

siconfi = SiconfiClient()


# =========================================================
# DIRETÓRIO DE CACHE
# =========================================================

BASE_DIR = Path(__file__).resolve().parent

CACHE_DIR = BASE_DIR / "cache"

CACHE_DIR.mkdir(
    parents=True,
    exist_ok=True,
)


# =========================================================
# JOBS EM EXECUÇÃO
# =========================================================

jobs = {}

jobs_lock = threading.Lock()


# =========================================================
# FUNÇÕES BÁSICAS
# =========================================================

def obter_valor(registro, *campos):
    for campo in campos:
        valor = registro.get(campo)

        if valor is not None and valor != "":
            return valor

    return None


def normalizar_numero(valor):
    if valor is None:
        return None

    if isinstance(valor, (int, float)):
        return valor

    texto = str(valor).strip()

    if not texto:
        return None

    try:
        return float(texto)

    except ValueError:
        pass

    try:
        texto = (
            texto
            .replace(".", "")
            .replace(",", ".")
        )

        return float(texto)

    except ValueError:
        return None


# =========================================================
# IDENTIFICAÇÃO DO CACHE
# =========================================================

def criar_id_consulta(
    anexo,
    cod_conta,
    coluna,
):
    texto = (
        f"{anexo}|"
        f"{cod_conta}|"
        f"{coluna}"
    )

    return hashlib.sha256(
        texto.encode("utf-8")
    ).hexdigest()[:20]


def caminho_cache(job_id):
    return (
        CACHE_DIR
        / f"{job_id}.json"
    )


def carregar_cache(job_id):
    arquivo = caminho_cache(job_id)

    if not arquivo.exists():
        return {
            "dados": {}
        }

    try:
        with open(
            arquivo,
            "r",
            encoding="utf-8",
        ) as f:
            return json.load(f)

    except (
        OSError,
        json.JSONDecodeError,
    ):
        return {
            "dados": {}
        }


def salvar_cache(
    job_id,
    conteudo,
):
    arquivo = caminho_cache(job_id)

    temporario = (
        CACHE_DIR
        / f"{job_id}.tmp"
    )

    with open(
        temporario,
        "w",
        encoding="utf-8",
    ) as f:
        json.dump(
            conteudo,
            f,
            ensure_ascii=False,
            indent=2,
        )

    temporario.replace(
        arquivo
    )


# =========================================================
# LEITURA DOS REGISTROS DO SICONFI
# =========================================================

def encontrar_valor(
    registros,
    cod_conta,
    coluna,
):
    candidatos = []

    for registro in registros:
        codigo = str(
            obter_valor(
                registro,
                "cod_conta",
                "co_conta",
            )
            or ""
        )

        nome_coluna = str(
            obter_valor(
                registro,
                "coluna",
                "no_coluna",
            )
            or ""
        )

        if codigo != str(cod_conta):
            continue

        if nome_coluna != str(coluna):
            continue

        valor = obter_valor(
            registro,
            "valor",
            "vl_conta",
        )

        valor = normalizar_numero(
            valor
        )

        if valor is not None:
            candidatos.append(
                valor
            )

    if not candidatos:
        return None

    #
    # Por enquanto não somamos múltiplas ocorrências
    # automaticamente, pois isso pode gerar dupla contagem.
    #
    return candidatos[0]


# =========================================================
# CATÁLOGO DE CONTAS
# =========================================================

def buscar_catalogo_contas(
    anexo,
):
    """
    Usa uma consulta real ao SICONFI apenas para descobrir
    quais contas e métricas existem naquele anexo.

    Araraquara foi escolhida como município de referência
    porque já validamos anteriormente que retorna dados.
    """

    codigo_referencia = "3503208"

    ano_referencia = (
        datetime.now().year - 1
    )

    registros = siconfi.buscar_rreo(
        exercicio=ano_referencia,
        periodo=PERIODO_ANUAL,
        anexo=anexo,
        codigo_ibge=codigo_referencia,
    )

    catalogo = {}

    for registro in registros:
        cod_conta = obter_valor(
            registro,
            "cod_conta",
            "co_conta",
        )

        conta = obter_valor(
            registro,
            "conta",
            "no_conta",
        )

        coluna = obter_valor(
            registro,
            "coluna",
            "no_coluna",
        )

        rotulo = obter_valor(
            registro,
            "rotulo",
            "no_rotulo",
        )

        if not cod_conta:
            continue

        if not conta:
            continue

        if not coluna:
            continue

        chave = (
            str(cod_conta),
            str(coluna),
        )

        catalogo[chave] = {
            "cod_conta": str(
                cod_conta
            ),

            "conta": str(
                conta
            ),

            "coluna": str(
                coluna
            ),

            "rotulo": str(
                rotulo or ""
            ),
        }

    contas = list(
        catalogo.values()
    )

    contas.sort(
        key=lambda item: (
            item["conta"],
            item["coluna"],
        )
    )

    return contas


# =========================================================
# CONSULTA MUNICÍPIO + ANO
# =========================================================

def consultar_municipio_ano(
    municipio,
    ano,
    anexo,
    cod_conta,
    coluna,
):
    try:
        registros = siconfi.buscar_rreo(
            exercicio=ano,
            periodo=PERIODO_ANUAL,
            anexo=anexo,
            codigo_ibge=municipio[
                "codigo"
            ],
        )

        valor = encontrar_valor(
            registros,
            cod_conta,
            coluna,
        )

        return {
            "sucesso": True,

            "codigo": municipio[
                "codigo"
            ],

            "municipio": municipio[
                "nome"
            ],

            "uf": municipio[
                "uf"
            ],

            "ano": ano,

            "valor": valor,
        }

    except Exception as erro:
        return {
            "sucesso": False,

            "codigo": municipio[
                "codigo"
            ],

            "municipio": municipio[
                "nome"
            ],

            "uf": municipio[
                "uf"
            ],

            "ano": ano,

            "erro": str(
                erro
            ),
        }


# =========================================================
# JOB NACIONAL
# =========================================================

def executar_job(
    job_id,
    anexo,
    cod_conta,
    conta,
    coluna,
):
    try:
        municipios = (
            siconfi
            .buscar_municipios()
        )

        ano_atual = (
            datetime.now().year
        )

        anos = list(
            range(
                ANO_INICIAL,
                ano_atual + 1,
            )
        )

        cache = carregar_cache(
            job_id
        )

        dados_cache = cache.get(
            "dados",
            {}
        )

        tarefas = []

        for municipio in municipios:
            codigo = municipio[
                "codigo"
            ]

            if codigo not in dados_cache:
                dados_cache[codigo] = {
                    "municipio": municipio[
                        "nome"
                    ],

                    "uf": municipio[
                        "uf"
                    ],

                    "valores": {},
                }

            valores = dados_cache[
                codigo
            ].setdefault(
                "valores",
                {},
            )

            for ano in anos:
                ano_texto = str(
                    ano
                )

                #
                # Se a chave já existe,
                # inclusive com valor null,
                # significa que essa combinação
                # já foi consultada anteriormente.
                #
                if ano_texto in valores:
                    continue

                tarefas.append(
                    (
                        municipio,
                        ano,
                    )
                )

        total = len(
            tarefas
        )

        with jobs_lock:
            jobs[
                job_id
            ].update(
                {
                    "status": "executando",

                    "total": total,

                    "concluidas": 0,

                    "erros": 0,

                    "municipios": len(
                        municipios
                    ),

                    "anos": anos,
                }
            )

        #
        # Tudo já estava no cache.
        #
        if total == 0:
            with jobs_lock:
                jobs[
                    job_id
                ][
                    "status"
                ] = "concluido"

            return

        desde_ultimo_salvamento = 0

        with ThreadPoolExecutor(
            max_workers=MAX_WORKERS
        ) as executor:
            futuros = []

            for (
                municipio,
                ano,
            ) in tarefas:
                futuro = executor.submit(
                    consultar_municipio_ano,
                    municipio,
                    ano,
                    anexo,
                    cod_conta,
                    coluna,
                )

                futuros.append(
                    futuro
                )

            for futuro in as_completed(
                futuros
            ):
                resultado = futuro.result()

                codigo = resultado[
                    "codigo"
                ]

                ano = str(
                    resultado[
                        "ano"
                    ]
                )

                if resultado[
                    "sucesso"
                ]:
                    dados_cache[
                        codigo
                    ][
                        "valores"
                    ][
                        ano
                    ] = resultado.get(
                        "valor"
                    )

                else:
                    #
                    # Erro de comunicação NÃO entra
                    # como cache definitivo.
                    #
                    # Assim poderá ser tentado novamente.
                    #
                    with jobs_lock:
                        jobs[
                            job_id
                        ][
                            "erros"
                        ] += 1

                with jobs_lock:
                    jobs[
                        job_id
                    ][
                        "concluidas"
                    ] += 1

                desde_ultimo_salvamento += 1

                #
                # Salva frequentemente para não perder
                # progresso se o programa for fechado.
                #
                if (
                    desde_ultimo_salvamento
                    >= 25
                ):
                    salvar_cache(
                        job_id,
                        {
                            "versao": 1,

                            "anexo": anexo,

                            "cod_conta": (
                                cod_conta
                            ),

                            "conta": conta,

                            "coluna": coluna,

                            "anos": anos,

                            "atualizado_em": (
                                datetime.now()
                                .isoformat()
                            ),

                            "dados": (
                                dados_cache
                            ),
                        },
                    )

                    desde_ultimo_salvamento = 0

        salvar_cache(
            job_id,
            {
                "versao": 1,

                "anexo": anexo,

                "cod_conta": cod_conta,

                "conta": conta,

                "coluna": coluna,

                "anos": anos,

                "atualizado_em": (
                    datetime.now()
                    .isoformat()
                ),

                "dados": dados_cache,
            },
        )

        with jobs_lock:
            jobs[
                job_id
            ][
                "status"
            ] = "concluido"

    except Exception as erro:
        with jobs_lock:
            jobs[
                job_id
            ].update(
                {
                    "status": "erro",

                    "mensagem": str(
                        erro
                    ),
                }
            )


# =========================================================
# ROTAS HTML
# =========================================================

@app.route("/")
def index():
    return render_template(
        "index.html"
    )


def renderizar_painel(visao, escopo_inicial="municipios", pagina_ativa=None):
    titulos = {
        "receitas": "Receitas Orçamentárias",
        "despesas": "Despesas Orçamentárias",
        "funcao": "Despesas por Função",
    }
    return render_template(
        "painel_rreo.html",
        visao=visao,
        titulo= titulos[visao],
        escopo_inicial=escopo_inicial,
        pagina_ativa=pagina_ativa or visao,
        ano_inicial=ANO_INICIAL,
        ano_final=datetime.now().year,
    )


@app.route("/painel-rreo")
@app.route("/receitas")
def painel_rreo():
    return renderizar_painel("receitas")


@app.route("/despesas")
def painel_despesas():
    return renderizar_painel("despesas")


@app.route("/funcao")
def painel_funcao():
    return renderizar_painel("funcao")


@app.route("/municipio")
def painel_municipio():
    visao = request.args.get("visao", "receitas")
    if visao not in {"receitas", "despesas", "funcao"}:
        visao = "receitas"
    return renderizar_painel(visao, "municipio", "municipio")


# =========================================================
# API INTERNA DO NOSSO PAINEL
# =========================================================

@app.route("/api/painel/contas")
def api_painel_contas():
    try:
        contas = listar_contas_painel(
            request.args.get("visao", "receitas"),
            request.args.get("tipo", "orcamentaria"),
        )
        return jsonify({"sucesso": True, "contas": contas})
    except ConsultaRreoError as erro:
        return jsonify({"sucesso": False, "erro": str(erro)}), 400


@app.route("/api/painel/colunas")
def api_painel_colunas():
    try:
        colunas = listar_colunas_painel(
            request.args.get("visao", "receitas"),
            request.args.get("tipo", "orcamentaria"),
            request.args.get("codigo_conta") or None,
        )
        return jsonify({"sucesso": True, "colunas": colunas})
    except ConsultaRreoError as erro:
        return jsonify({"sucesso": False, "erro": str(erro)}), 400


@app.route("/api/painel/municipios")
def api_painel_municipios():
    try:
        return jsonify({
            "sucesso": True,
            "municipios": listar_municipios(uf=request.args.get("uf") or None),
        })
    except ConsultaRreoError as erro:
        return jsonify({"sucesso": False, "erro": str(erro)}), 400


@app.route("/api/painel/ufs")
def api_painel_ufs():
    try:
        return jsonify({"sucesso": True, "ufs": listar_ufs()})
    except ConsultaRreoError as erro:
        return jsonify({"sucesso": False, "erro": str(erro)}), 400


@app.route("/api/painel/limites")
def api_painel_limites():
    try:
        coluna_id = request.args.get("coluna_id")
        limites = listar_limites_periodos(
            request.args.get("visao", "receitas"),
            request.args.get("tipo", "orcamentaria"),
            request.args.get("codigo_conta") or None,
            int(coluna_id) if coluna_id else None,
        )
        return jsonify({"sucesso": True, **limites})
    except (ConsultaRreoError, TypeError, ValueError) as erro:
        return jsonify({"sucesso": False, "erro": str(erro)}), 400


@app.route("/api/painel/matriz", methods=["POST"])
def api_painel_matriz():
    dados = request.get_json(silent=True) or {}
    try:
        matriz = consultar_matriz_painel(
            visao=dados.get("visao", "receitas"),
            tipo=dados.get("tipo", "orcamentaria"),
            escopo=dados.get("escopo", "municipios"),
            codigo_conta=dados.get("codigo_conta") or None,
            codigo_ibge=(
                int(dados["codigo_ibge"])
                if dados.get("codigo_ibge") not in (None, "")
                else None
            ),
            coluna_id=int(dados.get("coluna_id")),
            periodicidade=dados.get("periodicidade", "anual"),
            ano_inicial=int(dados.get("ano_inicial")),
            ano_final=int(dados.get("ano_final")),
            bimestre_inicial=int(dados.get("bimestre_inicial", 1)),
            bimestre_final=int(dados.get("bimestre_final", 6)),
        )
        return jsonify({"sucesso": True, **matriz})
    except (ConsultaRreoError, TypeError, ValueError, KeyError) as erro:
        return jsonify(
            {"sucesso": False, "erro": str(erro) or "Parâmetros inválidos."}
        ), 400


def _normalizar_texto(valor):
    texto = unicodedata.normalize("NFKD", str(valor or ""))
    return "".join(letra for letra in texto if not unicodedata.combining(letra)).casefold()


def _coluna_padrao(visao, tipo):
    preferencias = {
        "receitas": ("previsao atualizada",),
        "despesas": ("dotacao atualizada",),
        "funcao": ("dotacao atualizada", "despesas liquidadas ate o bimestre"),
    }
    colunas = listar_colunas_painel(visao, tipo)
    for termo in preferencias[visao]:
        for coluna in colunas:
            if termo in _normalizar_texto(coluna["nome"]):
                return coluna["id"]
    if not colunas:
        raise ConsultaRreoError("Não há coluna disponível para exportação.")
    return colunas[0]["id"]


def _consultar_dados_requisicao(dados, *, visao=None, coluna_id=None):
    return consultar_matriz_painel(
        visao=visao or dados.get("visao", "receitas"),
        tipo=dados.get("tipo", "orcamentaria"),
        escopo=dados.get("escopo", "municipios"),
        codigo_conta=dados.get("codigo_conta") or None,
        codigo_ibge=int(dados["codigo_ibge"]) if dados.get("codigo_ibge") else None,
        coluna_id=int(coluna_id or dados.get("coluna_id")),
        periodicidade=dados.get("periodicidade", "anual"),
        ano_inicial=int(dados.get("ano_inicial")),
        ano_final=int(dados.get("ano_final")),
        bimestre_inicial=int(dados.get("bimestre_inicial", 1)),
        bimestre_final=int(dados.get("bimestre_final", 6)),
    )


def _adicionar_planilha_matriz(workbook, nome, matriz):
    planilha = workbook.create_sheet(nome[:31])
    cabecalho = [matriz["titulo_linha"]]
    if matriz["escopo"] == "municipios":
        cabecalho.append("Código IBGE")
    else:
        cabecalho.append("Código da conta RREO")
    cabecalho.extend(periodo["rotulo"] for periodo in matriz["periodos"])
    planilha.append(cabecalho)
    for celula in planilha[1]:
        celula.font = Font(bold=True)
        celula.fill = PatternFill("solid", fgColor="B9E5F4")
    rotulos = matriz.get("qualidade", {}).get("rotulos", {})
    for linha in matriz["linhas"]:
        registro = [
            linha["rotulo"],
            linha.get("codigo_ibge") or linha.get("codigo_conta") or linha.get("id"),
        ]
        for periodo in matriz["periodos"]:
            valor = linha.get("valores", {}).get(periodo["id"])
            if valor is not None:
                registro.append(valor)
            else:
                estado = linha.get("qualidade", {}).get(periodo["id"])
                registro.append(rotulos.get(estado, estado or "Sem informação"))
        planilha.append(registro)
        planilha.cell(planilha.max_row, 1).alignment = Alignment(
            indent=min(int(linha.get("nivel", 0)), 2)
        )
    planilha.freeze_panes = "C2"
    planilha.auto_filter.ref = planilha.dimensions
    planilha.column_dimensions["A"].width = 62
    planilha.column_dimensions["B"].width = 24
    for coluna in planilha.iter_cols(min_col=3, max_col=planilha.max_column):
        planilha.column_dimensions[coluna[0].column_letter].width = 20
    return planilha


def _adicionar_metadados(workbook, matrizes):
    planilha = workbook.create_sheet("Metadados")
    planilha.append(["Campo", "Valor"])
    planilha.append(["Fonte", "SICONFI — RREO, base histórica local"])
    planilha.append(["Regra anual", "Valores publicados no 6º bimestre"])
    planilha.append(["Gerado em", datetime.now().isoformat(timespec="seconds")])
    planilha.append(["Observação", "A hierarquia é a estrutura de apresentação do RREO, não equivalência PCASP."])
    planilha.append([])
    planilha.append(["Estado", "Significado"])
    for codigo, rotulo in matrizes[0].get("qualidade", {}).get("rotulos", {}).items():
        planilha.append([codigo, rotulo])
    for celula in planilha[1]:
        celula.font = Font(bold=True)
    planilha.column_dimensions["A"].width = 34
    planilha.column_dimensions["B"].width = 90


@app.route("/api/painel/download", methods=["POST"])
def api_painel_download():
    dados = request.get_json(silent=True) or {}
    try:
        matrizes = []
        if dados.get("escopo") == "municipio":
            nomes = {
                "receitas": "Receitas",
                "despesas": "Despesas",
                "funcao": "Despesas por função",
            }
            for visao in ("receitas", "despesas", "funcao"):
                coluna_id = (
                    int(dados["coluna_id"])
                    if visao == dados.get("visao")
                    else _coluna_padrao(visao, dados.get("tipo", "orcamentaria"))
                )
                matrizes.append((nomes[visao], _consultar_dados_requisicao(
                    dados, visao=visao, coluna_id=coluna_id
                )))
            municipio = matrizes[0][1]["municipio"]
            nome_arquivo = f"municipio_{municipio['codigo_ibge']}_rreo.xlsx"
        else:
            matriz = _consultar_dados_requisicao(dados)
            matrizes.append(("Consulta", matriz))
            nome_arquivo = f"{dados.get('visao', 'rreo')}_{dados.get('ano_inicial')}_{dados.get('ano_final')}.xlsx"

        workbook = Workbook()
        workbook.remove(workbook.active)
        for nome, matriz in matrizes:
            _adicionar_planilha_matriz(workbook, nome, matriz)
        _adicionar_metadados(workbook, [matriz for _, matriz in matrizes])
        arquivo = BytesIO()
        workbook.save(arquivo)
        arquivo.seek(0)
        resposta = send_file(
            arquivo,
            as_attachment=True,
            download_name=nome_arquivo,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        resposta.headers["X-Filename"] = nome_arquivo
        return resposta
    except (ConsultaRreoError, TypeError, ValueError, KeyError) as erro:
        return jsonify({"sucesso": False, "erro": str(erro) or "Parâmetros inválidos."}), 400

@app.route(
    "/api/rreo/contas"
)
def api_contas():
    anexo = request.args.get(
        "anexo",
        "RREO-Anexo 01",
    )

    try:
        contas = listar_contas_locais(
            anexo
        )

        return jsonify(
            {
                "sucesso": True,

                "contas": contas,
            }
        )

    except ConsultaRreoError as erro:
        return jsonify(
            {
                "sucesso": False,

                "erro": str(
                    erro
                ),
            }
        ), 500


@app.route(
    "/api/rreo/matriz",
    methods=["POST"],
)
def api_matriz():
    dados = request.get_json(silent=True) or {}

    try:
        item_id = int(dados.get("item_id"))
        coluna_id = int(dados.get("coluna_id"))

        ano_inicial = dados.get("ano_inicial")
        ano_final = dados.get("ano_final")
        if ano_inicial not in (None, ""):
            ano_inicial = int(ano_inicial)
        else:
            ano_inicial = None
        if ano_final not in (None, ""):
            ano_final = int(ano_final)
        else:
            ano_final = None

        bimestres = [int(item) for item in dados.get("bimestres", [])]

        matriz = consultar_matriz(
            anexo=dados.get("anexo", ""),
            item_id=item_id,
            coluna_id=coluna_id,
            uf=dados.get("uf"),
            ano_inicial=ano_inicial,
            ano_final=ano_final,
            bimestres=bimestres,
        )

        return jsonify({"sucesso": True, **matriz})
    except (ConsultaRreoError, TypeError, ValueError) as erro:
        return jsonify(
            {
                "sucesso": False,
                "erro": str(erro) or "Parâmetros inválidos.",
            }
        ), 400


@app.route(
    "/api/rreo/iniciar",
    methods=["POST"],
)
def iniciar_consulta():
    dados = (
        request.get_json(
            silent=True
        )
        or {}
    )

    anexo = dados.get(
        "anexo"
    )

    cod_conta = dados.get(
        "cod_conta"
    )

    conta = dados.get(
        "conta"
    )

    coluna = dados.get(
        "coluna"
    )

    if not all(
        [
            anexo,
            cod_conta,
            coluna,
        ]
    ):
        return jsonify(
            {
                "sucesso": False,

                "erro": (
                    "Parâmetros "
                    "incompletos."
                ),
            }
        ), 400

    job_id = criar_id_consulta(
        anexo,
        cod_conta,
        coluna,
    )

    with jobs_lock:
        job_existente = jobs.get(
            job_id
        )

        if (
            job_existente
            and
            job_existente.get(
                "status"
            )
            in (
                "iniciando",
                "executando",
            )
        ):
            return jsonify(
                {
                    "sucesso": True,

                    "job_id": job_id,
                }
            )

        jobs[
            job_id
        ] = {
            "status": "iniciando",

            "total": 0,

            "concluidas": 0,

            "erros": 0,

            "conta": conta,

            "coluna": coluna,
        }

    thread = threading.Thread(
        target=executar_job,

        args=(
            job_id,
            anexo,
            cod_conta,
            conta,
            coluna,
        ),

        daemon=True,
    )

    thread.start()

    return jsonify(
        {
            "sucesso": True,

            "job_id": job_id,
        }
    )


@app.route(
    "/api/rreo/status/<job_id>"
)
def status_consulta(job_id):
    with jobs_lock:
        job = jobs.get(
            job_id
        )

        if job:
            return jsonify(
                job
            )

    #
    # Flask pode ter sido reiniciado.
    # Nesse caso verificamos se existe cache.
    #
    cache = carregar_cache(
        job_id
    )

    if cache.get(
        "dados"
    ):
        return jsonify(
            {
                "status": "concluido",

                "cache": True,
            }
        )

    return jsonify(
        {
            "status": (
                "nao_encontrado"
            )
        }
    ), 404


@app.route(
    "/api/rreo/tabela/<job_id>"
)
def tabela_consulta(job_id):
    cache = carregar_cache(
        job_id
    )

    dados = cache.get(
        "dados",
        {},
    )

    anos = cache.get(
        "anos",
        list(
            range(
                ANO_INICIAL,
                datetime.now().year
                + 1,
            )
        ),
    )

    linhas = []

    for codigo, item in dados.items():
        linhas.append(
            {
                "codigo": codigo,

                "municipio": item.get(
                    "municipio",
                    ""
                ),

                "uf": item.get(
                    "uf",
                    ""
                ),

                "valores": item.get(
                    "valores",
                    {},
                ),
            }
        )

    linhas.sort(
        key=lambda item: (
            item["uf"],
            item["municipio"],
        )
    )

    return jsonify(
        {
            "anos": anos,

            "linhas": linhas,

            "conta": cache.get(
                "conta"
            ),

            "coluna": cache.get(
                "coluna"
            ),

            "anexo": cache.get(
                "anexo"
            ),
        }
    )


if __name__ == "__main__":
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(
        debug=debug,
        threaded=True,
        use_reloader=debug,
    )
