SICONFI_BASE_URL = (
    "https://apidatalake.tesouro.gov.br/ords/cdwhprd/siconfi/tt"
)

REQUEST_TIMEOUT = 90

ANO_INICIAL = 2018

# 6º bimestre = fechamento anual do RREO
PERIODO_ANUAL = 6

# Número de consultas simultâneas.
# Vamos começar conservadoramente.
MAX_WORKERS = 4