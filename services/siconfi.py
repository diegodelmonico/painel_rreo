import requests

from config import SICONFI_BASE_URL, REQUEST_TIMEOUT


class SiconfiError(Exception):
    """Erro de comunicação ou resposta da API SICONFI."""


class SiconfiClient:
    def __init__(self):
        self.base_url = SICONFI_BASE_URL.rstrip("/")

        self.session = requests.Session()

        self.session.headers.update(
            {
                "Accept": "application/json",
                "User-Agent": "Painel-CSGP/1.0",
            }
        )

    def _get(self, endpoint, params=None):
        url = f"{self.base_url}/{endpoint.lstrip('/')}"

        try:
            resposta = self.session.get(
                url,
                params=params,
                timeout=REQUEST_TIMEOUT,
            )

            resposta.raise_for_status()

        except requests.RequestException as erro:
            raise SiconfiError(
                f"Erro ao consultar o SICONFI: {erro}"
            ) from erro

        try:
            return resposta.json()

        except ValueError as erro:
            raise SiconfiError(
                "O SICONFI retornou uma resposta que não é JSON válido."
            ) from erro

    def buscar_entes(self):
        dados = self._get("entes")

        return dados.get("items", [])

    def buscar_municipios(self):
        entes = self.buscar_entes()

        municipios = []

        for ente in entes:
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
            key=lambda item: (
                item["uf"],
                item["nome"],
            )
        )

        return municipios

    def buscar_rreo(
        self,
        exercicio,
        periodo,
        anexo,
        codigo_ibge,
    ):
        params = {
            "an_exercicio": int(exercicio),
            "nr_periodo": int(periodo),
            "co_esfera": "M",
            "co_tipo_demonstrativo": "RREO",
            "no_anexo": anexo,
            "id_ente": str(codigo_ibge),
        }

        dados = self._get(
            "rreo",
            params=params,
        )

        return dados.get("items", [])