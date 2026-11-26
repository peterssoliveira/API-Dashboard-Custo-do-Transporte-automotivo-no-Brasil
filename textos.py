"""Textos exibidos na interface e formatadores numéricos."""
from __future__ import annotations


def numero(valor: float, casas: int = 1) -> str:
    """Formata número no padrão brasileiro (1.234,5)."""
    return f"{valor:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def moeda(valor: float) -> str:
    """Formata valor em reais sem centavos."""
    return "R$ " + numero(valor, 0)


COMO_LER = {
    "mapa": "Cada estado é colorido pelo indicador escolhido; a borda grossa marca o estado selecionado. "
            "Clique em um estado para analisá-lo.",
    "marcas": "Frota registrada, no estado selecionado, dos modelos do catálogo somados por marca "
              "(frota não é venda). Passe o mouse sobre uma coluna para ver o valor.",
    "veiculos": "Meses de renda per capita necessários para comprar cada veículo, do mais barato ao mais caro. "
                "A coluna é o estado (cor = faixa de preço); o losango preto é o Brasil. "
                "Passe o mouse sobre uma coluna para ver os números.",
    "ranking": "Os 27 estados ordenados do mais acessível (topo) ao menos acessível. "
               "A cor indica a região; a borda preta, o estado selecionado.",
    "dispersao": "Cada ponto é um estado. Se os pontos sobem da esquerda para a direita, "
                 "estados mais ricos têm mais unidades do modelo na frota.",
    "faixas": "Muda com o \"Indicador do mapa\": mostra o valor do estado (negrito), do Brasil e a mediana de cada "
              "região, por faixa de preço do veículo (indicadores que não dependem do carro têm uma coluna só). "
              "Quanto mais escuro, maior o valor.",
    "ranking_comb": "Os 27 estados ordenados pelo peso do combustível na renda per capita, para o veículo escolhido. "
                    "A cor indica a região; a borda preta, o estado selecionado.",
    "custo_veiculos": "Custo mensal de combustível de cada veículo no estado selecionado (cor = faixa de preço); "
                      "o losango preto é o Brasil. Passe o mouse sobre uma coluna para ver os números.",
}

METODOLOGIA = """FONTES
- IBGE (PNAD Contínua 2025): rendimento nominal mensal domiciliar per capita por UF.
- IBGE: UFs, regiões, contorno dos estados (malhas) e população.
- FIPE (API Parallelum v2): preço de referência de cada veículo.
- Senatran/RENAVAM: frota por UF, marca/modelo e ano de fabricação.
- ANP: preço médio de revenda da gasolina C comum e do diesel S-10 por UF (levantamento semanal, mês mais recente).

MÉTODO
Índice de acessibilidade = preço FIPE ÷ renda domiciliar per capita mensal da UF (meses de renda).
Frota por mil habitantes = frota ÷ população × 1.000.
Custo mensal de combustível = preço do litro na UF × km por mês ÷ consumo do modelo (km/l). Premissas: 1.000 km por mês
e consumo médio de referência de cada modelo (ciclo misto, valores aproximados editáveis em coleta.py); as pickups usam diesel S-10.
Combustível como % da renda per capita = custo mensal ÷ renda domiciliar per capita mensal da UF.
Frota recente = veículos fabricados no ano de referência da frota e no anterior (aproximação de vendas recentes)."""