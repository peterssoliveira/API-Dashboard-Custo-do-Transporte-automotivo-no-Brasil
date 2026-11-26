"""Gráficos em Matplotlib: cada função desenha em uma Figure existente, que a interface reutiliza."""
from __future__ import annotations

import numpy as np
from matplotlib import colormaps, colors
from matplotlib.cm import ScalarMappable
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Polygon
from matplotlib.path import Path

from textos import numero

CORES_REGIAO = {"Norte": "#2a9d8f", "Nordeste": "#e9a23b", "Centro-Oeste": "#8172b2", "Sudeste": "#d66b79", "Sul": "#5277a3"}
CORES_FAIXA = {"Popular": "#4c8bb5", "Média": "#e9a23b", "Alta": "#8e5a9b"}
ORDEM_REGIOES = list(CORES_REGIAO)
COR_BORDA, COR_DESTAQUE, COR_BRASIL, COR_UF = "#3a3a3a", "#111111", "#9aa5b1", "#c45b52"
ROTULO_FAIXA = {"Popular": "Popular\n< R$ 65 mil", "Média": "Média\nR$ 65 a 160 mil", "Alta": "Alta\n> R$ 160 mil",
                "Todos": "Todos os veículos"}


def _eixo(fig, grade: str = "y"):
    """Limpa a figura e cria um eixo com estilo padrão."""
    fig.clear()
    fig.set_layout_engine("constrained")
    ax = fig.add_subplot()
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis=grade, color="#e3e3e3", linewidth=0.8)
    ax.set_axisbelow(True)
    return ax


def _cor_texto(cor: tuple) -> str:
    """Branco sobre fundos escuros e preto sobre fundos claros."""
    r, g, b, _ = cor
    return "white" if 0.299 * r + 0.587 * g + 0.114 * b < 0.5 else "#111111"


def _dica(ax, eixo: str, ancoras: list, textos: list) -> dict:
    """Cria a dica (tooltip) de um gráfico de barras; eixo 'x' para colunas e 'y' para barras horizontais."""
    anot = ax.annotate("", xy=(0, 0), xytext=(10, 10), textcoords="offset points", fontsize=8.5, zorder=20,
                       multialignment="left",
                       bbox={"boxstyle": "round,pad=0.4", "fc": "white", "ec": "#777777", "alpha": 0.96})
    anot.set_visible(False)
    return {"ax": ax, "eixo": eixo, "ancoras": ancoras, "textos": textos, "anot": anot, "atual": None}


def mostrar_dica(dica: dict | None, evento) -> bool:
    """Atualiza a dica conforme o mouse; retorna True se a figura precisa ser redesenhada."""
    if dica is None:
        return False
    anot, ax, n = dica["anot"], dica["ax"], len(dica["textos"])
    idx = None
    if evento.inaxes is ax and evento.xdata is not None:
        pos = evento.xdata if dica["eixo"] == "x" else evento.ydata
        if 0 <= round(pos) < n and abs(pos - round(pos)) <= 0.5:
            idx = int(round(pos))
    if idx is None:
        mudou = anot.get_visible()
        anot.set_visible(False)
        dica["atual"] = None
        return mudou
    if idx == dica["atual"]:
        return False
    x, y = dica["ancoras"][idx]
    anot.xy = (x, y)
    anot.set_text(dica["textos"][idx])
    if dica["eixo"] == "x":
        direita = idx > n / 2
        anot.set_position((-10 if direita else 10, 10))
        anot.set_ha("right" if direita else "left")
        anot.set_va("bottom")
    else:
        longa = x > 0.6 * ax.get_xlim()[1]
        anot.set_position((-10 if longa else 10, 0))
        anot.set_ha("right" if longa else "left")
        anot.set_va("center")
    anot.set_visible(True)
    dica["atual"] = idx
    return True


def _area(anel: np.ndarray) -> float:
    """Área de um polígono (fórmula de Gauss)."""
    x, y = anel[:, 0], anel[:, 1]
    return 0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def _centroide(anel: np.ndarray) -> tuple[float, float]:
    """Centro de um polígono, usado para posicionar o rótulo da UF."""
    x, y = anel[:, 0], anel[:, 1]
    x1, y1 = np.roll(x, -1), np.roll(y, -1)
    cruz = x * y1 - x1 * y
    a = cruz.sum() / 2
    if abs(a) < 1e-12:
        return float(x.mean()), float(y.mean())
    return float(((x + x1) * cruz).sum() / (6 * a)), float(((y + y1) * cruz).sum() / (6 * a))


def preparar_geometrias(geojson: dict, sigla_por_cod: dict) -> list[dict]:
    """UFs do GeoJSON com contornos, área, centro e caminhos; ordenadas da menor para a maior área."""
    geoms = []
    for f in geojson["features"]:
        g = f["geometry"]
        poligonos = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        aneis = [np.asarray(p[0], dtype=float)[:, :2] for p in poligonos]
        geoms.append({"sigla": sigla_por_cod[str(f["properties"]["codarea"])], "aneis": aneis,
                      "area": sum(_area(a) for a in aneis), "centro": _centroide(max(aneis, key=_area)),
                      "paths": [Path(a) for a in aneis]})
    return sorted(geoms, key=lambda g: g["area"])


def _limites(geoms: list[dict]) -> tuple[float, float, float, float]:
    """Enquadramento do continente, ignorando ilhas pequenas."""
    pontos = np.vstack([a for g in geoms for a in g["aneis"] if _area(a) > 0.2])
    (x0, y0), (x1, y1) = pontos.min(axis=0), pontos.max(axis=0)
    return x0 - 0.8, x1 + 0.8, y0 - 0.8, y1 + 0.8


def uf_no_ponto(geoms: list[dict], lon: float, lat: float) -> str | None:
    """Sigla da UF que contém o ponto (as menores são testadas primeiro, para o DF vencer Goiás)."""
    for g in geoms:
        if any(p.contains_point((lon, lat)) for p in g["paths"]):
            return g["sigla"]
    return None


def desenhar_mapa(fig, tabela, geoms, coluna: str, rotulo: str, cmap: str, uf_sel: str):
    """Mapa coroplético das UFs com sigla, barra de cores e destaque da UF selecionada; retorna o eixo."""
    fig.clear()
    ax = fig.add_axes([0.0, 0.0, 0.86, 1.0])
    cax = fig.add_axes([0.89, 0.22, 0.022, 0.56])
    valores = tabela.set_index("sigla_uf")[coluna]
    norma = colors.Normalize(valores.min(), max(valores.max(), valores.min() + 1e-9))
    paleta = colormaps[cmap]

    for g in sorted(geoms, key=lambda g: -g["area"]):
        sel = g["sigla"] == uf_sel
        for anel in g["aneis"]:
            ax.add_patch(Polygon(anel, closed=True, facecolor=paleta(norma(valores[g["sigla"]])),
                                 edgecolor=COR_DESTAQUE if sel else COR_BORDA,
                                 linewidth=2.6 if sel else 0.7, zorder=3 if sel else 2))
    for g in geoms:
        ax.text(*g["centro"], g["sigla"], ha="center", va="center", fontsize=7.5, fontweight="bold", zorder=4,
                color=_cor_texto(paleta(norma(valores[g["sigla"]]))))

    x0, x1, y0, y1 = _limites(geoms)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect(1 / np.cos(np.deg2rad(-14)))
    ax.axis("off")
    cb = fig.colorbar(ScalarMappable(norma, paleta), cax=cax)
    cb.set_label(rotulo, fontsize=8)
    cb.ax.tick_params(labelsize=8)
    return ax


def _colunas_veiculos(fig, d, col_uf: str, col_br: str, rotulo_y: str, textos: list) -> dict:
    """Uma coluna por veículo (cor = faixa de preço) e um losango para o valor do Brasil."""
    ax = _eixo(fig)
    x = np.arange(len(d))
    ax.bar(x, d[col_uf], width=0.72, color=[CORES_FAIXA[f] for f in d["faixa"]])
    ax.plot(x, d[col_br], linestyle="none", marker="D", markersize=4.5, color=COR_DESTAQUE, zorder=4)
    ax.set_xticks(x, d["chave"], rotation=55, ha="right", fontsize=8)
    ax.set_xlim(-0.7, len(d) - 0.3)
    ax.set_ylabel(rotulo_y)
    ax.legend(handles=[Patch(color=c, label=f) for f, c in CORES_FAIXA.items()]
              + [Line2D([], [], linestyle="none", marker="D", markersize=5, color=COR_DESTAQUE, label="Brasil")],
              frameon=False, fontsize=8, loc="upper left", ncols=2)
    return _dica(ax, "x", list(zip(x, np.maximum(d[col_uf], d[col_br]))), textos)


def desenhar_barras_veiculos(fig, d, nome_uf: str) -> dict:
    """Meses de renda para comprar cada veículo na UF, do mais barato ao mais caro."""
    d = d.sort_values("preco_fipe").reset_index(drop=True)
    textos = [f"{r.chave} ({r.ano_modelo}) — {r.marca_cat}\nFaixa {r.faixa} · FIPE R$ {numero(r.preco_fipe, 0)}\n"
              f"{nome_uf}: {numero(r.meses_uf)} meses de renda\nBrasil: {numero(r.meses_br)} meses" for r in d.itertuples()]
    return _colunas_veiculos(fig, d, "meses_uf", "meses_br", "Meses de renda", textos)


def desenhar_custo_veiculos(fig, d, nome_uf: str, km_mes: int) -> dict:
    """Custo mensal de combustível de cada veículo na UF, do mais barato ao mais caro."""
    d = d.sort_values("custo_combustivel_mensal").reset_index(drop=True)
    textos = [f"{r.chave} ({r.ano_modelo}) — {r.combustivel}\n{numero(r.kml)} km/l · {numero(km_mes, 0)} km por mês\n"
              f"{nome_uf}: R$ {numero(r.custo_combustivel_mensal, 0)} ({numero(r.pct_renda_combustivel)}% da renda)\n"
              f"Brasil: R$ {numero(r.custo_br, 0)}" for r in d.itertuples()]
    return _colunas_veiculos(fig, d, "custo_combustivel_mensal", "custo_br", "R$ por mês", textos)


def desenhar_ranking(fig, tabela, coluna: str, rotulo: str, uf_sel: str) -> dict:
    """Barras horizontais das 27 UFs, com o menor valor no topo e cor por região."""
    d = tabela.sort_values(coluna)
    ax = _eixo(fig, grade="x")
    y = np.arange(len(d))
    barras = ax.barh(y, d[coluna], color=[CORES_REGIAO[r] for r in d["regiao"]],
                     edgecolor=[COR_DESTAQUE if u == uf_sel else "none" for u in d["sigla_uf"]], linewidth=2)
    ax.set_yticks(y, d["sigla_uf"], fontsize=8)
    ax.invert_yaxis()
    ax.bar_label(barras, fmt="%.1f", fontsize=7.5, padding=2)
    ax.set_xlabel(rotulo)
    ax.legend(handles=[Patch(color=c, label=r) for r, c in CORES_REGIAO.items()], frameon=False, fontsize=8, loc="upper right")
    textos = [f"{r.uf} ({r.sigla_uf}) — {r.regiao}\n{rotulo}: {numero(getattr(r, coluna))}" for r in d.itertuples()]
    return _dica(ax, "y", [(val, i) for i, val in enumerate(d[coluna])], textos)


def desenhar_dispersao(fig, tabela, x: str, y: str, rotulo_x: str, rotulo_y: str, uf_sel: str) -> None:
    """Um ponto por UF, com linha de tendência linear e a UF selecionada circulada."""
    ax = _eixo(fig, grade="both")
    for regiao in ORDEM_REGIOES:
        g = tabela[tabela["regiao"] == regiao]
        ax.scatter(g[x], g[y], s=55, color=CORES_REGIAO[regiao], edgecolor="white", label=regiao, zorder=3)
    for r in tabela.itertuples():
        ax.annotate(r.sigla_uf, (getattr(r, x), getattr(r, y)), xytext=(4, 4), textcoords="offset points", fontsize=7)
    if tabela[x].std() > 0:
        a, b = np.polyfit(tabela[x], tabela[y], 1)
        xs = np.array([tabela[x].min(), tabela[x].max()])
        ax.plot(xs, a * xs + b, "--", color="#888888", linewidth=1, zorder=2)
    sel = tabela[tabela["sigla_uf"] == uf_sel]
    ax.scatter(sel[x], sel[y], s=220, facecolor="none", edgecolor=COR_DESTAQUE, linewidth=2, zorder=4)
    ax.set_xlabel(rotulo_x)
    ax.set_ylabel(rotulo_y)
    ax.legend(frameon=False, fontsize=8)


def desenhar_faixas(fig, t, nome_uf: str, rotulo: str, cmap: str, casas: int = 1, prefixo: str = "") -> None:
    """Mapa de calor do indicador por faixa de preço, com linhas para a UF, o Brasil e as regiões."""
    ax = _eixo(fig)
    ax.grid(False)
    for lado in ax.spines.values():
        lado.set_visible(False)
    valores = t.to_numpy(float)
    norma = colors.Normalize(np.nanmin(valores), max(np.nanmax(valores), np.nanmin(valores) + 1e-9))
    paleta = colormaps[cmap]
    ax.imshow(valores, cmap=paleta, norm=norma, aspect="auto")
    for (i, j), val in np.ndenumerate(valores):
        if np.isnan(val):
            ax.text(j, i, "—", ha="center", va="center", color="#777777")
            continue
        ax.text(j, i, prefixo + numero(val, casas), ha="center", va="center", fontsize=9,
                fontweight="bold" if i == 0 else "normal", color=_cor_texto(paleta(norma(val))))
    ax.set_xticks(range(t.shape[1]), [ROTULO_FAIXA[c] for c in t.columns], fontsize=8.5)
    ax.set_yticks(range(t.shape[0]), t.index, fontsize=8.5)
    ax.get_yticklabels()[0].set_fontweight("bold")
    ax.tick_params(length=0)
    for y in (0.5, 1.5):
        ax.axhline(y, color="white", linewidth=3)
    ax.set_title(rotulo + (" — por faixa de preço" if t.shape[1] > 1 else ""), fontsize=9, loc="left")


def desenhar_marcas(fig, d, nome_uf: str) -> dict:
    """Frota por marca (modelos do catálogo) na UF, em colunas."""
    ax = _eixo(fig)
    x = np.arange(len(d))
    barras = ax.bar(x, d["frota"], color=COR_UF, width=0.7)
    ax.bar_label(barras, labels=[numero(v, 0) for v in d["frota"]], fontsize=7.5, padding=2)
    ax.set_xticks(x, d["marca"], rotation=35, ha="right", fontsize=8)
    ax.set_ylabel("Veículos na frota (unidades)")
    ax.set_title(f"Marcas em {nome_uf}", fontsize=10, loc="left")
    ax.yaxis.set_major_formatter(lambda v, _: numero(v, 0))
    total = d["frota"].sum()
    textos = [f"{r.marca}\n{numero(r.frota, 0)} veículos ({r.frota / total:.0%} do catálogo)" for r in d.itertuples()]
    return _dica(ax, "x", list(zip(x, d["frota"])), textos)
