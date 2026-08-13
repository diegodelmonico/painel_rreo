from collections import defaultdict
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.consultas_rreo import listar_contas_painel


for visao in ("receitas", "despesas", "funcao"):
    for tipo in ("orcamentaria", "intra"):
        grupos = defaultdict(list)
        for item in listar_contas_painel(visao, tipo):
            grupos[item["rotulo"].strip().casefold()].append(item)
        duplicados = [grupo for grupo in grupos.values() if len(grupo) > 1]
        print(f"{visao}/{tipo}: {len(duplicados)} rótulo(s) duplicado(s)")
        for grupo in duplicados:
            print(f"  {grupo[0]['conta']}")
            for item in grupo:
                print(f"    - {item['codigo']}")
