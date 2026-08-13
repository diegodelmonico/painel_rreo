# AGENTS.md — Contexto do Projeto Painel RREO

## 1. Propósito deste arquivo

Este arquivo serve como **handoff de contexto para o Codex**.

O projeto já passou por várias decisões arquiteturais importantes. Antes de alterar estrutura, schema, pipeline ou modelo semântico, leia este documento por completo.

Objetivo geral: construir um sistema durável para coleta, armazenamento, atualização, interpretação e visualização de dados fiscais dos municípios brasileiros a partir do SICONFI, com foco inicial nos demonstrativos RREO.

## 2. Projeto

Nome do projeto/repositório: **Painel RREO** (`painel_rreo`)

Nome público da aplicação: **Painel Finanças Municipais**

Diretório local principal:

```text
E:\Programação\finanças_municipais
```

Este é o caminho oficial do projeto. Não inventar outro caminho e não substituir por versões sem acentos.

## 3. Objetivo funcional

Construir um sistema que permita:

- armazenar dados históricos municipais do SICONFI;
- atualizar automaticamente a base quando novos RREOs forem publicados;
- preservar a estrutura original dos dados;
- permitir comparações históricas entre exercícios;
- lidar corretamente com mudanças de nomenclatura e classificação contábil;
- construir indicadores e conceitos analíticos estáveis ao longo do tempo;
- servir esses dados a um painel web;
- permanecer operacional por muitos anos, inclusive se houver mudanças futuras na taxonomia do SICONFI.

O painel **não deve depender de consultas online ao SICONFI para funcionar**.

## 4. Universo histórico já coletado

A coleta histórica foi concluída antes da consolidação deste projeto.

Fonte: **SICONFI API**

Cobertura:
- 5.570 municípios brasileiros
- 2016–2026
- todos os bimestres disponíveis
- RREO Anexo 01
- RREO Anexo 02

Quantidade exata de arquivos `.json.gz`:

```text
701.820
```

Arquivo de backup completo:

```text
E:\Programação\coletor_rreo\dados_rreo_completo.tar
```

Dados extraídos atualmente em:

```text
E:\Programação\finanças_municipais\data\raw\dados_rreo
```

A contagem de arquivos `.json.gz` extraídos foi verificada e também é 701.820.

O arquivo `.tar` deve ser mantido por enquanto como backup independente.

## 5. Validação da base histórica

A coleção histórica já foi validada:

- 701.820 arquivos `.json.gz`
- todos os gzip válidos
- todos os JSON válidos
- 0 erros de JSON

Estrutura típica:

```text
dados_rreo/
├── 2016/
│   ├── bimestre_1/
│   │   ├── rreo_anexo_01/
│   │   │   └── <codigo_ibge>.json.gz
│   │   └── rreo_anexo_02/
│   │       └── <codigo_ibge>.json.gz
│   ...
...
└── 2026/
```

## 6. Estrutura de cada JSON

Estrutura de alto nível:

```json
{
  "codigo_ibge": 1100015,
  "municipio": "Alta Floresta D'Oeste",
  "uf": "RO",
  "ano": 2026,
  "periodo": 1,
  "anexo": "...",
  "total_registros": 245,
  "dados": []
}
```

Cada item de `dados` possui estes campos:

```text
exercicio
demonstrativo
periodo
periodicidade
instituicao
cod_ibge
uf
populacao
anexo
esfera
rotulo
coluna
cod_conta
conta
valor
```

Esse formato foi verificado em amostras de 2017, 2020 e 2026.

## 7. Observação crítica sobre continuidade histórica

A estrutura técnica dos registros é relativamente estável, mas a **taxonomia e os nomes das contas mudam entre exercícios**.

Exemplo observado:

2017:

```text
cod_conta = ReceitaTributaria
conta = RECEITA TRIBUTÁRIA
```

2020:

```text
cod_conta = ReceitaTributaria
conta = IMPOSTOS, TAXAS E CONTRIBUIÇÕES DE MELHORIA
```

Isso demonstra que:

- `conta` não pode ser usada como identificador universal;
- a descrição textual original deve ser preservada;
- `cod_conta` é importante, mas não deve ser tratado automaticamente como identificador contábil eterno;
- comparabilidade histórica exige uma camada específica.

## 8. Decisão arquitetural central

Arquitetura conceitual atual:

```text
SICONFI
   ↓
SYNC
   ↓
RAW JSON.GZ imutável
   ↓
PROCESSAMENTO / PARQUET
   ↓
CORE ANALÍTICO (DuckDB)
   ↓
TAXONOMIA OFICIAL / PCASP
   ↓
CAMADA SEMÂNTICA
   ↓
PAINEL / API
```

SYNC e PIPELINE devem ser independentes.

Se novos JSONs forem colocados manualmente em `data\raw`, o pipeline deve ser capaz de descobri-los e processá-los sem depender do processo de download.

## 9. RAW

Diretório:

```text
E:\Programação\finanças_municipais\data\raw\dados_rreo
```

Princípios:

- arquivos originais são imutáveis;
- nunca normalizar sobrescrevendo os originais;
- nunca excluir informação histórica por mudanças semânticas;
- raw é a fonte primária para reconstrução do core;
- arquivos vazios também devem ser considerados parte válida do histórico de ingestão.

## 10. Camada intermediária Parquet

Diretório previsto:

```text
E:\Programação\finanças_municipais\data\processed\rreo_parquet
```

A estratégia atual é converter os JSON.GZ em Parquet por:

```text
ano + anexo
```

Exemplo:

```text
rreo_parquet/
├── 2016/
│   ├── anexo_01.parquet
│   ├── anexo_01_arquivos.parquet
│   ├── anexo_02.parquet
│   └── anexo_02_arquivos.parquet
...
└── 2026/
```

O arquivo `_arquivos.parquet` funciona como manifesto e registra inclusive arquivos vazios.

## 11. Script de conversão histórica

Arquivo atual:

```text
E:\Programação\finanças_municipais\pipeline\converter_historico.py
```

Dependências:

```text
duckdb
pyarrow
```

O script foi criado para:

- percorrer `.json.gz`;
- descompactar;
- transformar registros em Parquet;
- gerar manifesto;
- registrar vazios;
- registrar erros;
- escrever dados em lotes;
- usar arquivos temporários antes de substituir o destino final.

Foi executado com sucesso para:

```powershell
python pipeline\converter_historico.py --ano 2026 --anexo 1
```

Esse teste encontrou:

```text
16.710 arquivos
```

A carga histórica completa ainda **não deve ser disparada sem revisar as decisões de taxonomia descritas neste documento**.

## 12. Banco analítico

Tecnologia escolhida: **DuckDB**

Arquivo:

```text
E:\Programação\finanças_municipais\data\database\financas.duckdb
```

Motivos:

- banco analítico embutido;
- sem serviço externo;
- open source;
- adequado para leitura pesada e escrita ocasional;
- ótimo suporte a Parquet;
- adequado para implantação futura em VPS.

## 13. Schema atual do DuckDB

### etl_arquivos

```sql
CREATE TABLE IF NOT EXISTS etl_arquivos (
    arquivo_id BIGINT PRIMARY KEY,
    codigo_ibge INTEGER,
    ano INTEGER,
    bimestre INTEGER,
    anexo VARCHAR,
    caminho_arquivo VARCHAR,
    hash_arquivo VARCHAR,
    total_registros INTEGER,
    status_processamento VARCHAR,
    data_processamento TIMESTAMP,
    erro VARCHAR
);
```

### dim_municipio

```sql
CREATE TABLE IF NOT EXISTS dim_municipio (
    municipio_id BIGINT PRIMARY KEY,
    codigo_ibge INTEGER UNIQUE,
    nome VARCHAR,
    uf VARCHAR
);
```

### fato_populacao

```sql
CREATE TABLE IF NOT EXISTS fato_populacao (
    municipio_id BIGINT,
    ano INTEGER,
    populacao BIGINT,
    PRIMARY KEY (municipio_id, ano),
    FOREIGN KEY (municipio_id)
        REFERENCES dim_municipio(municipio_id)
);
```

### dim_periodo

```sql
CREATE TABLE IF NOT EXISTS dim_periodo (
    periodo_id BIGINT PRIMARY KEY,
    ano INTEGER,
    bimestre INTEGER,
    periodicidade VARCHAR,
    UNIQUE (ano, bimestre, periodicidade)
);
```

### dim_anexo

```sql
CREATE TABLE IF NOT EXISTS dim_anexo (
    anexo_id BIGINT PRIMARY KEY,
    codigo VARCHAR UNIQUE,
    descricao VARCHAR
);
```

### dim_item_rreo

```sql
CREATE TABLE IF NOT EXISTS dim_item_rreo (
    item_id BIGINT PRIMARY KEY,
    anexo_id BIGINT,
    rotulo VARCHAR,
    cod_conta VARCHAR,
    conta_original VARCHAR,
    FOREIGN KEY (anexo_id)
        REFERENCES dim_anexo(anexo_id)
);
```

### dim_coluna_rreo

```sql
CREATE TABLE IF NOT EXISTS dim_coluna_rreo (
    coluna_id BIGINT PRIMARY KEY,
    anexo_id BIGINT,
    nome_original VARCHAR,
    FOREIGN KEY (anexo_id)
        REFERENCES dim_anexo(anexo_id)
);
```

### fato_rreo

```sql
CREATE TABLE IF NOT EXISTS fato_rreo (
    municipio_id BIGINT,
    periodo_id BIGINT,
    anexo_id BIGINT,
    item_id BIGINT,
    coluna_id BIGINT,
    valor DOUBLE,
    FOREIGN KEY (municipio_id)
        REFERENCES dim_municipio(municipio_id),
    FOREIGN KEY (periodo_id)
        REFERENCES dim_periodo(periodo_id),
    FOREIGN KEY (anexo_id)
        REFERENCES dim_anexo(anexo_id),
    FOREIGN KEY (item_id)
        REFERENCES dim_item_rreo(item_id),
    FOREIGN KEY (coluna_id)
        REFERENCES dim_coluna_rreo(coluna_id)
);
```

## 14. Camada semântica atual

Já existem tabelas iniciais:

```text
sem_conceito
sem_mapeamento_item
sem_mapeamento_medida
```

A função da camada semântica é:

- consolidar conceitos analíticos;
- permitir comparação histórica;
- mapear múltiplas contas para um conceito comum;
- preservar vigência temporal;
- permitir relações 1→1, 1→N, N→1 ou N→N.

Exemplo conceitual:

```text
conceito: transferencias_intergovernamentais

2016–2018:
    conta A

2019–2026:
    conta B
  + conta C
  + conta D
```

A camada semântica não deve apagar nem reescrever o core.

## 15. Decisão nova e muito importante: Taxonomia SICONFI + PCASP

Antes da carga histórica definitiva, o projeto deve incorporar uma camada oficial de classificação.

### 15.1 Taxonomia SICONFI

O SICONFI publica taxonomias e tabelas de fatos por exercício.

O `cod_conta` presente no RREO parece ser um identificador ligado à taxonomia do demonstrativo, e não necessariamente um código PCASP numérico.

Precisamos modelar a taxonomia por exercício.

Sugestão:

```text
dim_taxonomia_rreo
------------------
taxonomia_id
ano
anexo
codigo_elemento
descricao
nivel
elemento_pai
...
```

### 15.2 PCASP

PCASP = Plano de Contas Aplicado ao Setor Público.

Deve ser versionado por exercício.

Sugestão:

```text
dim_pcasp
---------
pcasp_id
ano
codigo
descricao
codigo_pai
nivel
natureza
...
```

### 15.3 Relação Taxonomia ↔ PCASP

Quando existir correspondência oficial:

```text
map_taxonomia_pcasp
-------------------
taxonomia_id
pcasp_id
tipo_relacao
```

Essa relação deve usar documentação oficial quando disponível.

Não inferir relações contábeis apenas por similaridade textual.

## 16. Hierarquia de confiança para equivalência histórica

Quando for necessário determinar continuidade entre contas, usar sinais nessa ordem aproximada:

1. correspondência oficial da Taxonomia SICONFI;
2. correspondência oficial com PCASP;
3. código técnico estável entre exercícios;
4. posição hierárquica;
5. vigência temporal;
6. descrição textual;
7. comportamento dos valores apenas como evidência auxiliar.

Nunca usar IA ou similaridade textual como autoridade final.

## 17. Candidatos de equivalência

Pode ser criada futuramente uma tabela para sugestões automáticas:

```text
sem_candidato_mapeamento
```

Exemplo de campos:

```text
origem_antiga
origem_nova
ano_mudanca
similaridade_textual
similaridade_estrutural
evidencia_temporal
status
```

Status típico:

```text
pendente
validado
rejeitado
```

A máquina pode sugerir.

A camada semântica oficial só deve usar regras validadas.

## 18. Teste de ingestão já concluído

Diretório de amostra:

```text
E:\Programação\finanças_municipais\data\processed\amostra
```

Arquivos testados:

```text
anexo_01_1100015_2026.json
anexo_01_1100023_2017.json
anexo_01_1100023_2020.json
anexo_02_1100015_2026.json
```

Script:

```text
E:\Programação\finanças_municipais\pipeline\carregar_amostra.py
```

Resultados:

```text
2017 Anexo 01 → 400 registros
2020 Anexo 01 → 433 registros
2026 Anexo 01 → 245 registros
2026 Anexo 02 → 289 registros
```

Total:

```text
1.367 registros
```

Validação do DuckDB:

```text
fato_rreo:   1367
etl_arquivos: 4
municipios:    2
periodos:      3
anexos:        2
itens:       158
colunas:      26
populacao:     3
```

A execução repetida do loader retornou todos os quatro arquivos como `IGNORADO`.

Portanto o teste básico de idempotência funcionou.

## 19. Problemas conhecidos no loader de amostra

O `carregar_amostra.py` é um protótipo de correção, não um loader de produção.

Não utilizá-lo recursivamente sobre os 701.820 arquivos.

Problemas:

- faz SELECT/INSERT linha a linha;
- gera IDs via `MAX(id)+1`;
- não é apropriado para centenas de milhões de registros;
- idempotência atual é baseada principalmente em caminho;
- não calcula ainda `hash_arquivo`;
- arquivos vazios não eram registrados no protótipo inicial;
- `fato_rreo` ainda não possui referência direta à origem.

## 20. Melhoria recomendada antes da carga definitiva: proveniência

O schema deve considerar adicionar:

```text
arquivo_id
```

em:

```text
fato_rreo
```

ligando a:

```text
etl_arquivos
```

Motivos:

- saber exatamente qual arquivo raw originou cada fato;
- permitir reprocessamento;
- permitir atualização segura;
- permitir auditoria;
- facilitar exclusão/reinserção de registros de um arquivo alterado.

Fluxo ideal:

```text
descobrir arquivo
    ↓
registrar etl_arquivos como PROCESSANDO
    ↓
carregar fatos com arquivo_id
    ↓
validar
    ↓
marcar arquivo como SUCESSO
```

Tudo dentro de uma transação quando possível.

## 21. Arquivos vazios

Isso é importante.

Na coleta instrumentada histórica foram observadas muitas respostas sem registros.

Estimativa no intervalo instrumentado:

```text
290.705 respostas finais vazias
≈ 42,79%
```

Esse número pertence à parte instrumentada da coleta, não necessariamente ao universo histórico inteiro.

De qualquer forma, arquivos vazios devem ser registrados como estado válido.

Não devem ser reprocessados infinitamente.

Status sugeridos:

```text
sucesso
vazio
erro
processando
```

## 22. Telemetria histórica disponível

Na coleta antiga foram registrados aproximadamente:

```text
HTTP rows: 644.217
RREO requests: 644.003
success: 644.091
errors: 126
payload de rede: 59,495 GiB
latência média: 736,939 ms
mediana: 705,125 ms
P95: 1277,172 ms
P99: 1650,795 ms
tasks lógicas instrumentadas: 679.303
respostas finais vazias: 290.705
registros internos retornados: 173.858.803
```

Importante: não confundir arquivos, tasks, requisições HTTP e registros internos.

A instrumentação começou depois que a coleta já estava em andamento.

Portanto 173.858.803 não deve ser tratado como contagem exata de todos os registros da base histórica.

## 23. População

A população foi inicialmente colocada em `dim_municipio`, mas isso foi corrigido porque população varia no tempo.

Exemplo observado:

```text
Ariquemes 2017 → 105.896
Ariquemes 2020 → 107.863
```

Modelo atual:

```text
fato_populacao
--------------
municipio_id
ano
populacao
```

Ainda deve ser verificado se a população é sempre constante entre bimestres/anexos dentro do mesmo município/ano.

Se houver variação, o modelo precisará ganhar granularidade.

Não assumir silenciosamente que o valor é sempre único.

## 24. Estrutura principal do projeto

Arquitetura de diretórios consolidada:

```text
finanças_municipais\
├── app\
├── data\
│   ├── raw\
│   ├── processed\
│   └── database\
├── docs\
├── pipeline\
├── scripts\
├── services\
├── sync\
├── tests\
├── .gitignore
├── README.md
└── requirements.txt
```

Evitar criar novas pastas sem necessidade clara.

## 25. Arquivos já migrados ou existentes

Entre os arquivos relevantes já presentes no projeto estão:

```text
app\app.py
app\static\css\style.css
app\static\js\app.js
app\templates\base.html
app\templates\index.html
app\templates\painel_rreo.html

services\siconfi.py

scripts\coletor_histórico.py

pipeline\criar_banco.py
pipeline\carregar_amostra.py
pipeline\converter_historico.py

data\database\rreo_coletas.dump
data\database\schema.sql
data\database\financas.duckdb
```

O script `coletor_histórico.py` deve ser tratado como referência histórica, não como o updater incremental definitivo.

## 26. Banco antigo / Supabase

Existe dump validado:

```text
E:\Programação\coletor_rreo\backup_supabase\rreo_coletas.dump
```

Uma cópia/migração relacionada também pode existir em:

```text
E:\Programação\finanças_municipais\data\database\rreo_coletas.dump
```

Não expor:

- senhas;
- tokens;
- chaves;
- `.env`;
- credenciais Supabase.

## 27. Evidências de pesquisa

Pacote de evidências separado:

```text
E:\Pesquisa_RREO_Evidencias
```

Contém relatórios CSV/JSON, hashes, proveniência, README e material de artigo.

Scripts de pesquisa como:

```text
recalcular_auditoria.py
gerar_evidencias.py
```

não precisam entrar no aplicativo operacional.

## 28. Produção futura

Arquitetura provável:

```text
VPS Linux
├── Nginx
├── aplicação Python / API
├── DuckDB
├── scheduler
│   ├── cron
│   └── systemd timer
└── cache quando necessário
```

Fluxo:

```text
SICONFI
  ↓
sync incremental
  ↓
raw novo
  ↓
pipeline incremental
  ↓
DuckDB
  ↓
API/painel
```

O banco principal deve ser construído e benchmarkado localmente primeiro.

Só depois dimensionar o servidor de produção.

## 29. Princípios de desenvolvimento

### Simplicidade

Preferir arquitetura simples.

Não adicionar microserviços, filas, orquestradores, bancos distribuídos ou infraestrutura complexa sem necessidade comprovada.

### Durabilidade

Toda decisão deve considerar:

```text
"Isso continua funcionando daqui a 5 ou 10 anos?"
```

### Auditabilidade

Sempre preservar:

```text
origem
ano
anexo
conta original
coluna original
valor original
arquivo de origem
```

### Semântica separada do core

Nunca reescrever o histórico para fazê-lo parecer uniforme.

O histórico deve permanecer original.

A equivalência histórica pertence à camada semântica.

## 30. O que NÃO fazer

Não:

- carregar os 701.820 JSONs usando `carregar_amostra.py`;
- usar `conta` como identificador histórico;
- declarar duas contas equivalentes só porque os nomes são parecidos;
- fazer IA decidir automaticamente equivalência contábil;
- sobrescrever raw;
- remover valores originais;
- eliminar versões históricas da taxonomia;
- assumir que PCASP é estático;
- assumir que `cod_conta` é necessariamente um código PCASP;
- misturar regras analíticas nossas com taxonomia oficial;
- apagar o `.tar` de backup neste momento.

## 31. Próximo passo recomendado

Antes da carga histórica completa:

### ETAPA 1
Investigar a documentação oficial do SICONFI para 2016–2026:

- Taxonomia RREO;
- tabelas de fatos;
- XBRL/taxonomia quando disponível;
- identificadores usados em cada anexo;
- hierarquias;
- mudanças entre exercícios.

### ETAPA 2
Investigar PCASP por exercício:

- código;
- descrição;
- nível;
- hierarquia;
- natureza;
- alterações entre anos.

### ETAPA 3
Descobrir se existe relação oficial entre:

```text
Taxonomia RREO
↔
PCASP
```

e armazená-la.

### ETAPA 4
Ajustar o schema definitivo.

### ETAPA 5
Só então liberar a conversão/carga histórica completa.

## 32. Ordem de prioridade ao retomar o projeto

Ao abrir este projeto no Codex:

1. ler este `AGENTS.md`;
2. inspecionar `pipeline\criar_banco.py`;
3. inspecionar `pipeline\converter_historico.py`;
4. inspecionar schema atual do DuckDB;
5. NÃO iniciar a carga histórica inteira;
6. pesquisar/modelar Taxonomia SICONFI e PCASP;
7. propor alteração mínima do schema;
8. testar em pequena amostra;
9. somente depois preparar a carga histórica completa.

## 33. Forma de trabalho desejada

O desenvolvimento deve ser incremental:

```text
1 passo
→ testar
→ verificar resultado
→ próximo passo
```

Evitar despejar muitos comandos de uma vez.

Para mudanças grandes:
- preferir arquivo completo.

Para mudanças pequenas:
- indicar claramente o arquivo;
- indicar o trecho a substituir;
- fornecer o conteúdo novo.

Sempre informar o caminho completo quando houver risco de ambiguidade.

## 34. Regra de ouro

O sistema deve separar claramente quatro níveis:

```text
DADO ORIGINAL
    ↓
ESTRUTURA OFICIAL
    ↓
INTERPRETAÇÃO ANALÍTICA
    ↓
APRESENTAÇÃO
```

Ou seja:

```text
RAW
    ↓
CORE
    ↓
TAXONOMIA / PCASP
    ↓
SEMÂNTICA
    ↓
PAINEL
```

Essa separação é essencial para garantir comparabilidade, auditabilidade e longevidade do sistema.

## 35. Estado atual resumido

Já concluído:

```text
✓ coleta histórica
✓ validação dos 701.820 JSON.GZ
✓ extração para projeto consolidado
✓ criação inicial do DuckDB
✓ schema base
✓ teste de ingestão de 4 arquivos
✓ validação de 1.367 registros
✓ idempotência básica
✓ criação do conversor JSON.GZ → Parquet
✓ teste do conversor em 2026 / Anexo 01
```

Em aberto:

```text
□ Taxonomia SICONFI versionada
□ PCASP versionado
□ relação Taxonomia ↔ PCASP
□ revisão definitiva do schema
□ proveniência arquivo_id → fato_rreo
□ loader histórico de alto desempenho
□ carga histórica completa
□ sync incremental
□ camada semântica validada
□ API/painel definitivo
□ deploy
```

## 36. Contexto conceitual final

O objetivo não é simplesmente construir um banco contendo números do RREO.

O objetivo é construir uma **infraestrutura analítica histórica de finanças municipais brasileiras** que consiga distinguir:

```text
"o que foi publicado"
```

de:

```text
"o que esse dado significa"
```

e de:

```text
"como ele deve ser comparado historicamente".
```

A arquitetura deve proteger essa distinção em todas as futuras implementações.
