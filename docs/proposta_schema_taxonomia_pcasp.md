# Proposta mínima de schema — Taxonomia Siconfi, PCASP e mapeamentos oficiais

Data da análise: 2026-08-10

Status: proposta para validação. Este documento não autoriza a carga histórica completa.

## 1. Objetivo

Incorporar ao projeto a estrutura oficial necessária para distinguir:

1. o fato publicado no RREO;
2. o elemento da Taxonomia Siconfi vigente no exercício;
3. a versão do PCASP/PCASP Estendido;
4. a regra oficial utilizada para derivar uma linha ou medida do RREO a partir da MSC;
5. os conceitos analíticos próprios da camada semântica.

A proposta mantém o core original e não declara equivalência histórica automaticamente.

## 2. Evidências verificadas

### 2.1 Taxonomia Siconfi

A STN publica versões anuais da Taxonomia Siconfi e Tabelas de Fatos específicas para RREO de municípios. As tabelas identificam elementos, eixos e membros XBRL, por exemplo:

```text
siconfi-cor:ReceitaTributaria
siconfi-dim:PrevisaoInicialMember
siconfi-dim:EstagiosReceitaOrcamentariaAxis
```

O campo `cod_conta` dos JSONs corresponde ao nome local de um elemento XBRL, sem o prefixo do namespace. Ele não deve ser tratado como código PCASP.

Fontes oficiais:

- https://siconfi.tesouro.gov.br/siconfi/pages/public/taxonomia/taxonomia_list.jsf
- https://siconfi.tesouro.gov.br/siconfi/pages/public/conteudo/conteudo.jsf?id=46903
- https://siconfi.tesouro.gov.br/siconfi/pages/public/arquivo/conteudo/2016_Tabela_de_Fatos_RREO_Municipios.pdf
- https://siconfi.tesouro.gov.br/siconfi/pages/public/arquivo/conteudo/2026_Tabela_de_fatos_rreo_municipios_20022026.pdf

### 2.2 PCASP

O PCASP Federação e o PCASP Estendido são publicados por exercício. A partir de 2025, as duas visões são fornecidas em um único arquivo, separáveis por atributo próprio.

Fontes oficiais:

- https://www.gov.br/tesouronacional/pt-br/contabilidade-e-custos/federacao/plano-de-contas-aplicado-ao-setor-publico-pcasp-1
- https://www.gov.br/tesouronacional/pt-br/contabilidade-e-custos/federacao/edicoes-anteriores-pcasp/edicoes-anteriores-pcasp-federacao

### 2.3 Mapeamentos oficiais do RREO

Na documentação da MSC, a STN publica planilhas de mapeamento do RREO. Elas não representam uma relação simples `elemento RREO -> conta PCASP`.

As regras observadas nos Anexos 01 e 02 combinam:

- prefixos ou listas de contas contábeis;
- natureza da receita e natureza da despesa;
- função e subfunção;
- modalidade e outras informações complementares;
- mês ou ausência de mês;
- saldo final ou movimentação no período;
- tratamento de débito/crédito;
- inclusões, exclusões e listas;
- fórmulas entre medidas ou linhas.

Fonte oficial:

- https://www.siconfi.tesouro.gov.br/siconfi/pages/public/conteudo/conteudo.jsf?id=12503

Comparação realizada:

| Exercício | Empacotamento observado | Anexo 01 | Anexo 02 |
|---|---|---:|---:|
| 2018 | um workbook com vários anexos | 228 linhas | 418 linhas |
| 2020 | ZIP com um workbook por anexo e abas auxiliares | 227 linhas | 418 linhas |
| 2026 | ZIP com um workbook por anexo | 225 linhas | 422 linhas |

Exemplo de mudança oficial encontrada no critério de dotação inicial do Anexo 02:

```text
2018: conta começada por 52211 ou 5221901
2020: conta começada por 52211
2026: conta começada por 52211
```

Isso exige vigência por exercício e preservação literal da regra oficial.

## 3. Limitações do schema atual

1. `fato_rreo` não referencia `etl_arquivos`.
2. `dim_item_rreo` não registra exercício nem versão da taxonomia.
3. A combinação atual de item inclui texto original, mas não prova identidade ou continuidade oficial.
4. `dim_coluna_rreo` não distingue versões anuais das medidas.
5. Não existe catálogo de documentos oficiais, versões ou hashes.
6. Não existe estrutura capaz de guardar regras oficiais com múltiplos componentes e filtros.
7. `data/database/schema.sql` ainda não representa o schema efetivo.

## 4. Alteração mínima proposta

### 4.1 Proveniência do fato

Adicionar de forma inicialmente anulável:

```sql
ALTER TABLE fato_rreo ADD COLUMN arquivo_id BIGINT;
```

O banco definitivo deve associar essa coluna a `etl_arquivos(arquivo_id)`. A estratégia exata de migração e criação da chave estrangeira deve ser testada em uma cópia pequena do DuckDB.

Também é recomendado tornar único o identificador lógico do arquivo processado, considerando pelo menos caminho canônico e hash.

### 4.2 Catálogo de fontes oficiais

```sql
CREATE TABLE fonte_oficial (
    fonte_id BIGINT PRIMARY KEY,
    tipo_fonte VARCHAR NOT NULL,
    exercicio INTEGER,
    titulo VARCHAR NOT NULL,
    versao VARCHAR,
    data_publicacao DATE,
    data_obtencao TIMESTAMP NOT NULL,
    url_origem VARCHAR NOT NULL,
    nome_arquivo VARCHAR,
    hash_sha256 VARCHAR,
    observacao VARCHAR
);
```

`tipo_fonte` deve distinguir, por exemplo:

```text
taxonomia_siconfi
tabela_fatos_rreo
sintese_alteracoes_rreo
pcasp_federacao
pcasp_estendido
mapeamento_rreo_msc
```

### 4.3 Versões e elementos da Taxonomia Siconfi

```sql
CREATE TABLE dim_taxonomia_versao (
    taxonomia_versao_id BIGINT PRIMARY KEY,
    exercicio INTEGER NOT NULL,
    codigo_versao VARCHAR,
    data_vigencia DATE,
    fonte_id BIGINT NOT NULL,
    UNIQUE (exercicio, codigo_versao),
    FOREIGN KEY (fonte_id) REFERENCES fonte_oficial(fonte_id)
);

CREATE TABLE dim_taxonomia_elemento (
    taxonomia_elemento_id BIGINT PRIMARY KEY,
    taxonomia_versao_id BIGINT NOT NULL,
    namespace_prefixo VARCHAR NOT NULL,
    codigo_elemento VARCHAR NOT NULL,
    descricao_original VARCHAR,
    tipo_elemento VARCHAR,
    period_type VARCHAR,
    balance_type VARCHAR,
    abstract BOOLEAN,
    UNIQUE (taxonomia_versao_id, namespace_prefixo, codigo_elemento),
    FOREIGN KEY (taxonomia_versao_id)
        REFERENCES dim_taxonomia_versao(taxonomia_versao_id)
);

CREATE TABLE taxonomia_relacao (
    taxonomia_relacao_id BIGINT PRIMARY KEY,
    taxonomia_versao_id BIGINT NOT NULL,
    tipo_relacao VARCHAR NOT NULL,
    elemento_origem_id BIGINT NOT NULL,
    elemento_destino_id BIGINT NOT NULL,
    role_uri VARCHAR,
    arcrole_uri VARCHAR,
    ordem DOUBLE,
    peso DOUBLE,
    preferred_label VARCHAR,
    FOREIGN KEY (taxonomia_versao_id)
        REFERENCES dim_taxonomia_versao(taxonomia_versao_id),
    FOREIGN KEY (elemento_origem_id)
        REFERENCES dim_taxonomia_elemento(taxonomia_elemento_id),
    FOREIGN KEY (elemento_destino_id)
        REFERENCES dim_taxonomia_elemento(taxonomia_elemento_id)
);
```

`taxonomia_relacao` preserva redes de apresentação, cálculo e definição. Isso permite que o mesmo elemento apareça em mais de um anexo, quadro ou papel sem duplicar sua identidade.

Hierarquia e ordem devem vir dos linkbases XBRL quando disponíveis. Não devem ser inferidas apenas pela indentação dos rótulos.

### 4.4 Versões e contas do PCASP

```sql
CREATE TABLE dim_pcasp_versao (
    pcasp_versao_id BIGINT PRIMARY KEY,
    exercicio INTEGER NOT NULL,
    edicao VARCHAR,
    fonte_id BIGINT NOT NULL,
    UNIQUE (exercicio, edicao),
    FOREIGN KEY (fonte_id) REFERENCES fonte_oficial(fonte_id)
);

CREATE TABLE dim_pcasp_conta (
    pcasp_conta_id BIGINT PRIMARY KEY,
    pcasp_versao_id BIGINT NOT NULL,
    codigo VARCHAR NOT NULL,
    descricao_original VARCHAR NOT NULL,
    codigo_pai VARCHAR,
    nivel INTEGER,
    natureza_saldo VARCHAR,
    indicador_federacao BOOLEAN,
    indicador_estendido BOOLEAN,
    UNIQUE (pcasp_versao_id, codigo),
    FOREIGN KEY (pcasp_versao_id)
        REFERENCES dim_pcasp_versao(pcasp_versao_id)
);
```

Os indicadores Federação/Estendido evitam presumir que as duas publicações sempre serão arquivos separados.

### 4.5 Versão e regra oficial de mapeamento do RREO

Primeiro deve ser preservada a regra oficial de forma literal e auditável. A decomposição automática em componentes vem depois.

```sql
CREATE TABLE map_rreo_versao (
    mapeamento_versao_id BIGINT PRIMARY KEY,
    exercicio INTEGER NOT NULL,
    anexo VARCHAR NOT NULL,
    edicao_mdf VARCHAR,
    fonte_id BIGINT NOT NULL,
    UNIQUE (exercicio, anexo, edicao_mdf),
    FOREIGN KEY (fonte_id) REFERENCES fonte_oficial(fonte_id)
);

CREATE TABLE map_rreo_regra (
    regra_id BIGINT PRIMARY KEY,
    mapeamento_versao_id BIGINT NOT NULL,
    taxonomia_elemento_id BIGINT,
    taxonomia_medida_elemento_id BIGINT,
    quadro VARCHAR,
    linha_ordem INTEGER,
    linha_original VARCHAR,
    medida_original VARCHAR,
    criterio_conta_original VARCHAR,
    criterio_ic_original VARCHAR,
    formula_original VARCHAR,
    planilha_origem VARCHAR NOT NULL,
    aba_origem VARCHAR NOT NULL,
    celula_origem VARCHAR,
    status_estruturacao VARCHAR NOT NULL DEFAULT 'bruto',
    FOREIGN KEY (mapeamento_versao_id)
        REFERENCES map_rreo_versao(mapeamento_versao_id),
    FOREIGN KEY (taxonomia_elemento_id)
        REFERENCES dim_taxonomia_elemento(taxonomia_elemento_id),
    FOREIGN KEY (taxonomia_medida_elemento_id)
        REFERENCES dim_taxonomia_elemento(taxonomia_elemento_id)
);
```

Status sugeridos:

```text
bruto
estruturado
validado
rejeitado
```

Uma tabela `map_rreo_regra_componente` só deve ser introduzida depois que a gramática real das regras de vários exercícios estiver documentada. Criá-la agora exigiria adivinhar operadores e tipos ainda não inventariados.

### 4.6 Associação opcional do fato à taxonomia

Depois de carregar e validar os elementos oficiais de cada exercício:

```sql
ALTER TABLE fato_rreo ADD COLUMN taxonomia_elemento_id BIGINT;
ALTER TABLE fato_rreo ADD COLUMN taxonomia_medida_elemento_id BIGINT;
```

A resolução deve usar no mínimo:

```text
exercício do período
anexo
cod_conta
coluna original
eixo e membro dimensional quando disponíveis
```

Não preencher apenas por similaridade textual.

## 5. O que não criar neste momento

Não criar ainda uma tabela binária definitiva:

```text
map_taxonomia_pcasp(taxonomia_id, pcasp_id)
```

Ela não consegue representar filtros, listas, exclusões, informações complementares, tipos de saldo ou fórmulas. Uma relação binária poderá existir futuramente apenas para correspondências oficiais realmente 1:1 e claramente documentadas.

Também não alterar ainda as tabelas `sem_*`. A semântica analítica continua separada das estruturas oficiais.

## 6. Ordem segura de implementação

1. Criar teste de migração em um DuckDB temporário com a amostra atual.
2. Adicionar `arquivo_id` ao fato e validar proveniência dos 1.367 registros.
3. Transformar `schema.sql` em fonte de schema reproduzível e manter `criar_banco.py` sincronizado.
4. Criar `fonte_oficial` e as tabelas de versão, ainda vazias.
5. Ingerir somente metadados de uma taxonomia recente e uma antiga.
6. Validar correspondência exata entre `cod_conta` da amostra e elemento XBRL do mesmo exercício.
7. Ingerir PCASP de dois exercícios de teste.
8. Ingerir as regras oficiais dos Anexos 01 e 02 primeiro em formato bruto.
9. Só então desenhar o parser de componentes das regras.
10. Reavaliar o schema antes da carga histórica completa.

## 7. Questões ainda abertas

1. Confirmar a estrutura interna dos pacotes completos da Taxonomia Siconfi de 2016 e 2026.
2. Determinar como representar redes de apresentação XBRL quando o mesmo elemento aparece em mais de um quadro.
3. Confirmar se as Tabelas de Fatos preservam todos os metadados necessários ou se os linkbases XBRL são obrigatórios.
4. Inventariar os mapeamentos disponíveis por exercício; a página atual da MSC apresenta mapeamentos do RREO a partir de 2018.
5. Definir o tratamento documental de 2016 e 2017 sem aplicar retroativamente regras posteriores.
6. Verificar a granularidade temporal real de `fato_populacao`.
7. Definir chaves naturais e estratégia de IDs sem `MAX(id)+1` para o loader de produção.

## 8. Decisão recomendada

Aprovar primeiro a camada de fontes e versões, porque ela é aditiva, auditável e não altera o significado dos fatos existentes.

A proveniência `arquivo_id -> fato_rreo` deve ser a primeira mudança operacional. As tabelas de taxonomia, PCASP e mapeamentos podem ser criadas vazias em seguida, mas a associação dos fatos aos elementos oficiais só deve ocorrer após validação em amostra.
