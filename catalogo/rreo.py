ANEXOS_RREO = {
    "RREO-Anexo 01": "Anexo 01 - Balanço Orçamentário",

    "RREO-Anexo 02": (
        "Anexo 02 - Demonstrativo da Execução das Despesas "
        "por Função/Subfunção"
    ),
}


def listar_anexos():
    return [
        {
            "codigo": codigo,
            "nome": nome,
        }
        for codigo, nome in ANEXOS_RREO.items()
    ]