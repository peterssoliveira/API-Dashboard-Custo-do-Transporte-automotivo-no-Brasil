<img width="1148" height="760" alt="image" src="https://github.com/user-attachments/assets/f15b9646-4420-4017-b954-79163d2d56a8" /># API-Dashboard - preco da mobilidade no Brasil

Nosso trabalho cruza os dados de preço de veículos pela renda per capta de cada estado e a população total desses carros em cada estado, também traz informações dos preços da gasolina e gasto por veículo, comparando os estados e regiões
Link do Youtube: https://youtu.be/dmZthtyBDms
Integrantes do grupo: Peter Silva de Souza Oliveira, Rafael Nogueira Gomide, Marcio Tavares

Para rodar: Baixe todos os códigos e tudo na mesma pasta rode Main.py, caso seja nescessário rode no cmd python -m pip install -r requirements.txt (dentro da pasta onde estão os códigos)

Códigos:
Main.py: é o app de fato que chama os outros códigos para rodar tudo.
Coleta.py: Busca os dados Pega estados, malha do mapa e população no IBGE, os preços de cada veículo na FIPE, a frota por estado e modelo na Senatran e o preço da gasolina e do diesel na ANP. Também guarda o catálogo dos 30 veículos, as faixas de preço e o consumo (km/l) de cada modelo.
Tratamento.py: transforma os dados brutos em indicadores. Calcula os meses de renda para comprar o veículo, a frota por mil habitantes, o custo mensal de combustível e seu peso na renda.
Visualização.py:desenha todos os gráficos: mapa clicável, barras por veículo, ranking de marcas, ranking dos estados, dispersão, mapa de calor por faixa de preço e custo de combustível por veículo, também mostra os balões de indicadores quando passa o mouse pelos gráficos
Textos.py:reúne os textos da interface.
requirements.txt: reúne as bibliotecas e pode ser instalado via py -m pip install -r
