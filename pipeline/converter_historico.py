from pathlib import Path
import argparse
import gzip
import hashlib
import json
import os
import time

import pyarrow as pa
import pyarrow.parquet as pq


BASE_DIR = Path(__file__).resolve().parents[1]

RAW_DIR = BASE_DIR / "data" / "raw" / "dados_rreo"
OUTPUT_DIR = BASE_DIR / "data" / "processed" / "rreo_parquet"

TAMANHO_LOTE = 100_000


SCHEMA_DADOS = pa.schema([
    ("exercicio", pa.int32()),
    ("periodo", pa.int16()),
    ("periodicidade", pa.string()),
    ("demonstrativo", pa.string()),
    ("instituicao", pa.string()),
    ("cod_ibge", pa.int32()),
    ("uf", pa.string()),
    ("populacao", pa.int64()),
    ("anexo", pa.string()),
    ("esfera", pa.string()),
    ("rotulo", pa.string()),
    ("coluna", pa.string()),
    ("cod_conta", pa.string()),
    ("conta", pa.string()),
    ("valor", pa.float64()),
    ("arquivo_origem", pa.string()),
])


SCHEMA_ARQUIVOS = pa.schema([
    ("codigo_ibge", pa.int32()),
    ("municipio", pa.string()),
    ("uf", pa.string()),
    ("ano", pa.int32()),
    ("bimestre", pa.int16()),
    ("anexo", pa.string()),
    ("caminho_arquivo", pa.string()),
    ("hash_arquivo", pa.string()),
    ("total_registros", pa.int32()),
    ("status", pa.string()),
    ("erro", pa.string()),
])


def identificar_anexo(nome_pasta):
    if nome_pasta == "rreo_anexo_01":
        return "RREO-Anexo 01"

    if nome_pasta == "rreo_anexo_02":
        return "RREO-Anexo 02"

    return nome_pasta


def escrever_lote(writer, registros):
    if not registros:
        return

    tabela = pa.Table.from_pylist(registros, schema=SCHEMA_DADOS)
    writer.write_table(tabela)
    registros.clear()


def calcular_sha256(caminho):
    sha256 = hashlib.sha256()
    with caminho.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
            sha256.update(bloco)
    return sha256.hexdigest()


def converter_grupo(ano, anexo_numero, bimestre=None):
    nome_pasta_anexo = f"rreo_anexo_{anexo_numero:02d}"
    nome_anexo = identificar_anexo(nome_pasta_anexo)

    destino_ano = OUTPUT_DIR / str(ano)
    destino_ano.mkdir(parents=True, exist_ok=True)

    sufixo_bimestre = f"_bimestre_{bimestre:02d}" if bimestre else ""
    destino_dados = (
        destino_ano / f"anexo_{anexo_numero:02d}{sufixo_bimestre}.parquet"
    )
    destino_manifesto = destino_ano / (
        f"anexo_{anexo_numero:02d}{sufixo_bimestre}_arquivos.parquet"
    )

    temp_dados = destino_dados.with_suffix(".parquet.tmp")
    temp_manifesto = destino_manifesto.with_suffix(".parquet.tmp")

    # Evita considerar uma execução interrompida como concluída.
    temp_dados.unlink(missing_ok=True)
    temp_manifesto.unlink(missing_ok=True)

    pasta_bimestre = f"bimestre_{bimestre}" if bimestre else "bimestre_*"
    arquivos = sorted(
        RAW_DIR.glob(f"{ano}/{pasta_bimestre}/{nome_pasta_anexo}/*.json.gz")
    )

    if not arquivos:
        print(f"Nenhum arquivo encontrado: {ano} / Anexo {anexo_numero:02d}")
        return

    print()
    print("=" * 70)
    print(f"ANO: {ano}")
    print(f"ANEXO: {anexo_numero:02d}")
    if bimestre:
        print(f"BIMESTRE: {bimestre}")
    print(f"ARQUIVOS: {len(arquivos):,}")
    print("=" * 70)

    inicio = time.time()

    writer_dados = pq.ParquetWriter(
        temp_dados,
        SCHEMA_DADOS,
        compression="zstd",
    )

    registros_lote = []
    manifesto = []

    total_registros = 0
    total_vazios = 0
    total_erros = 0

    for indice, caminho in enumerate(arquivos, start=1):
        codigo_ibge = None
        bimestre_arquivo = None

        try:
            bimestre_nome = caminho.parent.parent.name
            bimestre_arquivo = int(bimestre_nome.split("_")[-1])

            codigo_ibge = int(caminho.name.split(".")[0])
            hash_arquivo = calcular_sha256(caminho)

            with gzip.open(caminho, "rt", encoding="utf-8") as f:
                documento = json.load(f)

            dados = documento.get("dados", [])
            quantidade = len(dados)

            if quantidade == 0:
                status = "vazio"
                total_vazios += 1
            else:
                status = "sucesso"

            manifesto.append({
                "codigo_ibge": codigo_ibge,
                "municipio": documento.get("municipio"),
                "uf": documento.get("uf"),
                "ano": ano,
                "bimestre": bimestre_arquivo,
                "anexo": nome_anexo,
                "caminho_arquivo": str(caminho),
                "hash_arquivo": hash_arquivo,
                "total_registros": quantidade,
                "status": status,
                "erro": None,
            })

            for registro in dados:
                registros_lote.append({
                    "exercicio": registro.get("exercicio"),
                    "periodo": registro.get("periodo"),
                    "periodicidade": registro.get("periodicidade"),
                    "demonstrativo": registro.get("demonstrativo"),
                    "instituicao": registro.get("instituicao"),
                    "cod_ibge": registro.get("cod_ibge"),
                    "uf": registro.get("uf"),
                    "populacao": registro.get("populacao"),
                    "anexo": registro.get("anexo"),
                    "esfera": registro.get("esfera"),
                    "rotulo": registro.get("rotulo"),
                    "coluna": registro.get("coluna"),
                    "cod_conta": registro.get("cod_conta"),
                    "conta": registro.get("conta"),
                    "valor": registro.get("valor"),
                    "arquivo_origem": str(caminho),
                })

                total_registros += 1

                if len(registros_lote) >= TAMANHO_LOTE:
                    escrever_lote(writer_dados, registros_lote)

        except Exception as e:
            total_erros += 1

            manifesto.append({
                "codigo_ibge": codigo_ibge,
                "municipio": None,
                "uf": None,
                "ano": ano,
                "bimestre": bimestre_arquivo,
                "anexo": nome_anexo,
                "caminho_arquivo": str(caminho),
                "hash_arquivo": None,
                "total_registros": 0,
                "status": "erro",
                "erro": str(e),
            })

        if indice % 1000 == 0 or indice == len(arquivos):
            decorrido = time.time() - inicio

            velocidade = indice / decorrido if decorrido else 0

            print(
                f"{indice:,}/{len(arquivos):,} arquivos | "
                f"{total_registros:,} registros | "
                f"{total_vazios:,} vazios | "
                f"{total_erros:,} erros | "
                f"{velocidade:.1f} arquivos/s"
            )

    escrever_lote(writer_dados, registros_lote)
    writer_dados.close()

    tabela_manifesto = pa.Table.from_pylist(
        manifesto,
        schema=SCHEMA_ARQUIVOS,
    )

    pq.write_table(
        tabela_manifesto,
        temp_manifesto,
        compression="zstd",
    )

    os.replace(temp_dados, destino_dados)
    os.replace(temp_manifesto, destino_manifesto)

    duracao = time.time() - inicio

    print()
    print("CONCLUÍDO")
    print(f"Dados:      {destino_dados}")
    print(f"Manifesto:  {destino_manifesto}")
    print(f"Arquivos:   {len(arquivos):,}")
    print(f"Registros:  {total_registros:,}")
    print(f"Vazios:     {total_vazios:,}")
    print(f"Erros:      {total_erros:,}")
    print(f"Tempo:      {duracao / 60:.1f} minutos")


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--ano",
        type=int,
        help="Processa somente um ano.",
    )

    parser.add_argument(
        "--anexo",
        type=int,
        choices=[1, 2],
        help="Processa somente um anexo.",
    )

    parser.add_argument(
        "--bimestre",
        type=int,
        choices=range(1, 7),
        help="Processa somente um bimestre e cria Parquet específico.",
    )

    parser.add_argument(
        "--todos",
        action="store_true",
        help="Processa todo o histórico.",
    )

    args = parser.parse_args()

    if args.todos:
        if args.bimestre:
            parser.error("--bimestre não pode ser combinado com --todos.")
        for ano in range(2016, 2027):
            for anexo in (1, 2):
                converter_grupo(ano, anexo)

        return

    if args.ano and args.anexo:
        converter_grupo(args.ano, args.anexo, args.bimestre)
        return

    print("Informe --ano e --anexo, ou utilize --todos.")


if __name__ == "__main__":
    main()
