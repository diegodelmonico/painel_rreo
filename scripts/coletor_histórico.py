import os
import time
from datetime import datetime

from dotenv import load_dotenv

load_dotenv()

import requests
from supabase import create_client


SICONFI_URL = (
    "https://apidatalake.tesouro.gov.br/"
    "ords/cdwhprd/siconfi/tt"
)

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

ANO_INICIAL = 2016
ANO_FINAL = datetime.now().year

PERIODO = 6

ANEXOS = [
    "RREO-Anexo 01",
    "RREO-Anexo 02",
]

PAUSA = 1.1
TIMEOUT = 90


if not SUPABASE_URL:
    raise RuntimeError("SUPABASE_URL não configurada.")

if not SUPABASE_KEY:
    raise RuntimeError(
        "SUPABASE_SERVICE_ROLE_KEY não configurada."
    )


supabase = create_client(
    SUPABASE_URL,
    SUPABASE_KEY,
)

sessao = requests.Session()

sessao.headers.update(
    {
        "Accept": "application/json",
        "User-Agent": "Coletor-RREO/1.0",
    }
)


def api_get(endpoint, params=None):
    url = f"{SICONFI_URL}/{endpoint}"

    for tentativa in range(1, 4):
        try:
            resposta = sessao.get(
                url,
                params=params,
                timeout=TIMEOUT,
            )

            resposta.raise_for_status()

            return resposta.json()

        except Exception as erro:
            print(
                f"Erro tentativa {tentativa}/3:",
                erro,
            )

            if tentativa < 3:
                time.sleep(5)

    raise RuntimeError(
        "Falha definitiva na API SICONFI."
    )


def buscar_municipios():
    print("Buscando municípios...")

    dados = api_get("entes")

    municipios = []

    for item in dados.get("items", []):
        esfera = str(
            item.get("esfera")
            or item.get("co_esfera")
            or ""
        ).upper()

        if esfera != "M":
            continue

        codigo = (
            item.get("cod_ibge")
            or item.get("codigo_ibge")
            or item.get("id_ente")
            or item.get("co_ibge")
        )

        nome = (
            item.get("ente")
            or item.get("nome_ente")
            or item.get("no_ente")
            or ""
        )

        uf = (
            item.get("uf")
            or item.get("sigla_uf")
            or item.get("sg_uf")
            or ""
        )

        if codigo:
            municipios.append(
                {
                    "codigo": str(codigo),
                    "nome": str(nome),
                    "uf": str(uf),
                }
            )

    print(
        f"{len(municipios)} municípios encontrados."
    )

    return municipios


def ja_existe(
    codigo_ibge,
    ano,
    anexo,
):
    resposta = (
        supabase
        .table("rreo_coletas")
        .select("id")
        .eq("codigo_ibge", codigo_ibge)
        .eq("ano", ano)
        .eq("anexo", anexo)
        .eq("periodo", PERIODO)
        .limit(1)
        .execute()
    )

    return bool(resposta.data)


def buscar_rreo(
    codigo_ibge,
    ano,
    anexo,
):
    parametros = {
        "an_exercicio": ano,
        "nr_periodo": PERIODO,
        "co_esfera": "M",
        "co_tipo_demonstrativo": "RREO",
        "no_anexo": anexo,
        "id_ente": codigo_ibge,
    }

    dados = api_get(
        "rreo",
        parametros,
    )

    return dados.get(
        "items",
        []
    )


def salvar_supabase(
    municipio,
    ano,
    anexo,
    registros,
):
    registro = {
        "codigo_ibge": municipio["codigo"],
        "municipio": municipio["nome"],
        "uf": municipio["uf"],
        "ano": ano,
        "anexo": anexo,
        "periodo": PERIODO,
        "total_registros": len(registros),
        "dados_json": registros,
    }

    (
        supabase
        .table("rreo_coletas")
        .upsert(
            registro,
            on_conflict=(
                "codigo_ibge,"
                "ano,"
                "anexo,"
                "periodo"
            ),
        )
        .execute()
    )


def executar():
    municipios = buscar_municipios()

    anos = range(
        ANO_INICIAL,
        ANO_FINAL + 1,
    )

    total = (
        len(municipios)
        * len(list(anos))
        * len(ANEXOS)
    )

    atual = 0

    for anexo in ANEXOS:
        for ano in range(
            ANO_INICIAL,
            ANO_FINAL + 1,
        ):
            for municipio in municipios:
                atual += 1

                codigo = municipio["codigo"]

                print(
                    f"[{atual}/{total}] "
                    f"{municipio['nome']}/"
                    f"{municipio['uf']} "
                    f"| {ano} "
                    f"| {anexo}"
                )

                try:
                    if ja_existe(
                        codigo,
                        ano,
                        anexo,
                    ):
                        print("  Já existe. Pulando.")
                        continue

                    registros = buscar_rreo(
                        codigo,
                        ano,
                        anexo,
                    )

                    salvar_supabase(
                        municipio,
                        ano,
                        anexo,
                        registros,
                    )

                    print(
                        f"  OK: "
                        f"{len(registros)} registros."
                    )

                except Exception as erro:
                    print(
                        "  ERRO:",
                        erro,
                    )

                time.sleep(PAUSA)


if __name__ == "__main__":
    executar()