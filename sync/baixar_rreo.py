import json
import time
from datetime import datetime
from pathlib import Path

import requests


# ============================================================
# CONFIGURAÇÃO
# ============================================================

BASE_URL = (
    "https://apidatalake.tesouro.gov.br/"
    "ords/cdwhprd/siconfi/tt"
)

ANO_INICIAL = 2018

ANO_FINAL = datetime.now().year

PERIODO = 6

ANEXOS = [
    "RREO-Anexo 01",
    "RREO-Anexo 02",
]

PAUSA_ENTRE_REQUISICOES = 1.1

TIMEOUT = 90

MAX_TENTATIVAS = 3


# ============================================================
# PASTAS
# ============================================================

BASE_DIR = Path(__file__).resolve().parent

CACHE_DIR = (
    BASE_DIR
    / "cache_rreo"
)

CACHE_DIR.mkdir(
    parents=True,
    exist_ok=True,
)

PROGRESSO_FILE = (
    CACHE_DIR
    / "progresso.json"
)


# ============================================================
# SESSÃO HTTP
# ============================================================

session = requests.Session()

session.headers.update(
    {
        "Accept": "application/json",
        "User-Agent": "Painel-CSGP-Coletor/1.0",
    }
)


# ============================================================
# FUNÇÕES
# ============================================================

def requisicao(
    endpoint,
    params=None,
):
    url = (
        f"{BASE_URL}/"
        f"{endpoint.lstrip('/')}"
    )

    ultimo_erro = None

    for tentativa in range(
        1,
        MAX_TENTATIVAS + 1,
    ):
        try:
            resposta = session.get(
                url,
                params=params,
                timeout=TIMEOUT,
            )

            resposta.raise_for_status()

            return resposta.json()

        except (
            requests.RequestException,
            ValueError,
        ) as erro:
            ultimo_erro = erro

            print(
                f"\nERRO tentativa "
                f"{tentativa}/"
                f"{MAX_TENTATIVAS}: "
                f"{erro}"
            )

            if tentativa < MAX_TENTATIVAS:
                time.sleep(5)

    raise RuntimeError(
        f"Falha após "
        f"{MAX_TENTATIVAS} tentativas: "
        f"{ultimo_erro}"
    )


def buscar_municipios():
    print(
        "Buscando lista de municípios..."
    )

    dados = requisicao(
        "entes"
    )

    municipios = []

    for ente in dados.get(
        "items",
        [],
    ):
        esfera = str(
            ente.get("esfera")
            or ente.get("co_esfera")
            or ""
        ).upper()

        if esfera != "M":
            continue

        codigo = (
            ente.get("cod_ibge")
            or ente.get("codigo_ibge")
            or ente.get("id_ente")
            or ente.get("co_ibge")
        )

        nome = (
            ente.get("ente")
            or ente.get("nome_ente")
            or ente.get("no_ente")
            or ente.get("municipio")
            or ""
        )

        uf = (
            ente.get("uf")
            or ente.get("sigla_uf")
            or ente.get("sg_uf")
            or ""
        )

        if codigo is None:
            continue

        municipios.append(
            {
                "codigo": str(codigo),
                "nome": str(nome),
                "uf": str(uf),
            }
        )

    municipios.sort(
        key=lambda x: (
            x["uf"],
            x["nome"],
        )
    )

    print(
        f"{len(municipios)} "
        f"municípios encontrados."
    )

    return municipios


def nome_anexo_pasta(
    anexo,
):
    return (
        anexo
        .replace("RREO-", "")
        .replace(" ", "_")
        .replace(".", "_")
    )


def caminho_arquivo(
    anexo,
    ano,
    codigo_ibge,
):
    pasta = (
        CACHE_DIR
        / nome_anexo_pasta(
            anexo
        )
        / str(ano)
    )

    pasta.mkdir(
        parents=True,
        exist_ok=True,
    )

    return (
        pasta
        / f"{codigo_ibge}.json"
    )


def consultar_rreo(
    codigo_ibge,
    ano,
    anexo,
):
    params = {
        "an_exercicio": ano,
        "nr_periodo": PERIODO,
        "co_esfera": "M",
        "co_tipo_demonstrativo": (
            "RREO"
        ),
        "no_anexo": anexo,
        "id_ente": codigo_ibge,
    }

    dados = requisicao(
        "rreo",
        params=params,
    )

    return dados.get(
        "items",
        [],
    )


def salvar_json(
    arquivo,
    conteudo,
):
    temporario = arquivo.with_suffix(
        ".tmp"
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
        )

    temporario.replace(
        arquivo
    )


def salvar_progresso(
    dados,
):
    temporario = (
        PROGRESSO_FILE
        .with_suffix(".tmp")
    )

    with open(
        temporario,
        "w",
        encoding="utf-8",
    ) as f:
        json.dump(
            dados,
            f,
            ensure_ascii=False,
            indent=2,
        )

    temporario.replace(
        PROGRESSO_FILE
    )


# ============================================================
# COLETA
# ============================================================

def executar():
    municipios = buscar_municipios()

    anos = list(
        range(
            ANO_INICIAL,
            ANO_FINAL + 1,
        )
    )

    total = (
        len(municipios)
        * len(anos)
        * len(ANEXOS)
    )

    concluidas = 0
    baixadas = 0
    vazias = 0
    erros = 0

    inicio = time.time()

    print()
    print(
        "=" * 70
    )

    print(
        "COLETA NACIONAL DO RREO"
    )

    print(
        "=" * 70
    )

    print(
        f"Municípios: "
        f"{len(municipios)}"
    )

    print(
        f"Anos: "
        f"{ANO_INICIAL}"
        f"–"
        f"{ANO_FINAL}"
    )

    print(
        f"Anexos: "
        f"{len(ANEXOS)}"
    )

    print(
        f"Total máximo: "
        f"{total:,} requisições"
        .replace(",", ".")
    )

    print()

    try:
        for anexo in ANEXOS:

            print()
            print(
                "=" * 70
            )

            print(
                anexo
            )

            print(
                "=" * 70
            )

            for ano in anos:

                print()
                print(
                    f"ANO {ano}"
                )

                for municipio in municipios:

                    concluidas += 1

                    codigo = municipio[
                        "codigo"
                    ]

                    nome = municipio[
                        "nome"
                    ]

                    uf = municipio[
                        "uf"
                    ]

                    arquivo = (
                        caminho_arquivo(
                            anexo,
                            ano,
                            codigo,
                        )
                    )

                    #
                    # Já existe:
                    # não consulta novamente.
                    #
                    if arquivo.exists():

                        print(
                            f"[{concluidas}/{total}] "
                            f"JÁ EXISTE | "
                            f"{nome}/{uf} | "
                            f"{ano}"
                        )

                        continue

                    try:
                        registros = (
                            consultar_rreo(
                                codigo,
                                ano,
                                anexo,
                            )
                        )

                        conteudo = {
                            "codigo_ibge": codigo,
                            "municipio": nome,
                            "uf": uf,
                            "ano": ano,
                            "periodo": (
                                PERIODO
                            ),
                            "anexo": anexo,
                            "coletado_em": (
                                datetime.now()
                                .isoformat()
                            ),
                            "total_registros": (
                                len(registros)
                            ),
                            "registros": (
                                registros
                            ),
                        }

                        salvar_json(
                            arquivo,
                            conteudo,
                        )

                        if registros:

                            baixadas += 1

                            status = (
                                f"OK "
                                f"({len(registros)} "
                                f"registros)"
                            )

                        else:

                            vazias += 1

                            status = (
                                "SEM DADOS"
                            )

                    except Exception as erro:

                        erros += 1

                        status = (
                            f"ERRO: {erro}"
                        )

                    tempo_decorrido = (
                        time.time()
                        - inicio
                    )

                    media = (
                        tempo_decorrido
                        / concluidas
                    )

                    restantes = (
                        total
                        - concluidas
                    )

                    estimativa = (
                        media
                        * restantes
                    )

                    horas = (
                        estimativa
                        / 3600
                    )

                    print(
                        f"[{concluidas}/{total}] "
                        f"{status} | "
                        f"{nome}/{uf} | "
                        f"{ano} | "
                        f"restante ~"
                        f"{horas:.1f}h"
                    )

                    salvar_progresso(
                        {
                            "total": total,
                            "concluidas": (
                                concluidas
                            ),
                            "baixadas": (
                                baixadas
                            ),
                            "vazias": vazias,
                            "erros": erros,
                            "ultimo": {
                                "anexo": (
                                    anexo
                                ),
                                "ano": ano,
                                "municipio": (
                                    nome
                                ),
                                "uf": uf,
                                "codigo": (
                                    codigo
                                ),
                            },
                            "atualizado_em": (
                                datetime.now()
                                .isoformat()
                            ),
                        }
                    )

                    time.sleep(
                        PAUSA_ENTRE_REQUISICOES
                    )

    except KeyboardInterrupt:

        print()
        print()
        print(
            "Coleta interrompida "
            "pelo usuário."
        )

        print(
            "Todo o conteúdo já "
            "baixado foi preservado."
        )

        print(
            "Execute novamente para "
            "continuar."
        )

        return

    print()
    print(
        "=" * 70
    )

    print(
        "COLETA FINALIZADA"
    )

    print(
        "=" * 70
    )

    print(
        f"Arquivos com dados: "
        f"{baixadas}"
    )

    print(
        f"Arquivos sem dados: "
        f"{vazias}"
    )

    print(
        f"Erros: "
        f"{erros}"
    )


if __name__ == "__main__":
    executar()