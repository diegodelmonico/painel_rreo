# Painel RREO

Repositório do **Painel Finanças Municipais**, uma aplicação analítica dos
demonstrativos RREO municipais publicados no SICONFI.

Nome do repositório: `painel_rreo`.

Este projeto é independente do antigo `coletor_rreo`. O coletor histórico é
mantido apenas como referência; o painel, o pipeline analítico, a camada de
qualidade e as futuras atualizações pertencem a este repositório.

## Dados locais

Os dados RAW, Parquets, bancos DuckDB, dumps e arquivos de exportação não são
versionados. Eles permanecem em `data/` e podem ser reconstruídos pelos scripts
do pipeline. Essa separação evita publicar a base histórica e mantém o
repositório leve.

## Camada de consulta do painel

O core histórico permanece em `data/database/financas.duckdb`. Os filtros do
painel usam o banco materializado `data/database/painel_consulta.duckdb`, que
contém somente dimensões e disponibilidades agregadas. As matrizes consultam
os Parquets anuais em `data/processed/rreo_parquet`, evitando varrer todo o
core.

Depois de uma carga incremental, reconstrua a camada materializada:

```powershell
.\.venv\Scripts\python.exe pipeline\construir_camada_consulta.py
```

Para iniciar o painel local sem o recarregador duplicado de desenvolvimento:

```powershell
.\.venv\Scripts\python.exe -m app.app
```

O painel fica disponível em `http://127.0.0.1:5000`.

## Qualidade e cobertura

A camada `painel_consulta.duckdb` também materializa o estado dos arquivos RAW
por município, anexo, ano e bimestre. O painel diferencia zero publicado,
ausência provável de movimento, conta estrutural esperada ausente,
demonstrativo não encontrado e suspeita de falha.

As classificações de ausência são diagnósticos conservadores. `Possível falha`
não afirma que houve erro: indica evidência contraditória no mesmo período.
O RAW e o manifesto de ingestão continuam sendo a evidência auditável.
