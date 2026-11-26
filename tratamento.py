"""Tratamento: consolida as coletas em tabelas por UF e por UF x veículo e valida.

    python tratamento.py                 coleta, consolida, valida e imprime
    python tratamento.py --salvar-csv    também grava dados/base_consolidada.csv
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

import coleta

REGIOES = ["Norte", "Nordeste", "Centro-Oeste", "Sudeste", "Sul"]
FAIXA_INDEPENDENTE = {"renda_per_capita", "veiculos_por_mil_hab"}
COLUNAS_CSV = ["uf", "sigla_uf", "regiao", "renda_per_capita", "codigo_fipe", "marca", "modelo", "ano_modelo",
               "preco_fipe", "mes_referencia", "indice_acessibilidade", "chave", "faixa", "populacao",
               "frota_total", "veiculos_por_mil_hab", "kml", "combustivel", "preco_combustivel",
               "custo_combustivel_mensal", "pct_renda_combustivel", "marca_cat", "faixa_prevista",
               "frota_modelo", "frota_modelo_recente", "modelo_por_mil_hab", "recente_por_mil_hab"]


def _estados(c: dict) -> pd.DataFrame:
    """Uma linha por UF: renda, população, frota total e preços de combustível."""
    est = (c["ufs"].assign(renda_per_capita=c["ufs"]["sigla_uf"].map(coleta.RENDA_NOMINAL_2025).astype(float),
                           codarea=c["ufs"]["codigo_ibge"].astype(str))
                   .merge(c["populacao"][["sigla_uf", "populacao"]], on="sigla_uf")
                   .merge(c["frota"]["total"], on="sigla_uf", how="left"))
    if c.get("combustiveis"):
        est = (est.merge(c["combustiveis"]["gasolina"].rename(columns={"preco": "preco_gasolina"}), on="sigla_uf", how="left")
                  .merge(c["combustiveis"]["diesel"].rename(columns={"preco": "preco_diesel"}), on="sigla_uf", how="left"))
    est["veiculos_por_mil_hab"] = (est["frota_total"] / est["populacao"] * 1000).round(1)
    est["pos_renda"] = est["renda_per_capita"].rank(ascending=False, method="min").astype(int)
    est["pos_veiculos"] = est["veiculos_por_mil_hab"].rank(ascending=False, method="min").astype(int)
    return est


def _base(est: pd.DataFrame, veic: pd.DataFrame, frota: dict) -> pd.DataFrame:
    """Uma linha por UF e veículo, com acessibilidade e frota do modelo."""
    base = est.merge(veic, how="cross").merge(frota["modelos"], on=["sigla_uf", "chave"], how="left")
    colunas_frota = ["frota_modelo", "frota_modelo_recente"]
    base[colunas_frota] = base[colunas_frota].fillna(0)
    base["indice_acessibilidade"] = (base["preco_fipe"] / base["renda_per_capita"]).round(2)
    base["modelo_por_mil_hab"] = (base["frota_modelo"] / base["populacao"] * 1000).round(2)
    base["recente_por_mil_hab"] = (base["frota_modelo_recente"] / base["populacao"] * 1000).round(3)
    return base


def _custos_combustivel(base: pd.DataFrame, veic: pd.DataFrame, comb: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Custo mensal de combustível por UF e veículo; no veículo, o custo médio do Brasil."""
    base["preco_combustivel"] = base["preco_gasolina"].where(base["combustivel"] != "Diesel", base["preco_diesel"])
    base["custo_combustivel_mensal"] = (base["preco_combustivel"] * coleta.KM_POR_MES / base["kml"]).round(0)
    base["pct_renda_combustivel"] = (base["custo_combustivel_mensal"] / base["renda_per_capita"] * 100).round(1)
    preco_br = {"Gasolina": comb["gasolina"]["preco"].mean(), "Diesel": comb["diesel"]["preco"].mean()}
    renda_br = float(coleta.RENDA_NOMINAL_2025["BR"])
    veic = veic.assign(custo_br=lambda x: x["combustivel"].map(preco_br) * coleta.KM_POR_MES / x["kml"],
                       pct_br=lambda x: x["custo_br"] / renda_br * 100)
    return base, veic


def montar(c: dict) -> dict:
    """Une as coletas em 'est' (por UF) e 'base' (por UF e veículo), com metadados para a interface."""
    comb = c.get("combustiveis")
    veic = c["veiculos"]
    est = _estados(c)
    base = _base(est, veic, c["frota"])
    if comb:
        base, veic = _custos_combustivel(base, veic, comb)
    base["pos_acessibilidade"] = base.groupby("chave")["indice_acessibilidade"].rank(method="min").astype(int)
    return {
        "est": est, "base": base.sort_values(["chave", "sigla_uf"], ignore_index=True), "veic": veic,
        "renda_br": float(coleta.RENDA_NOMINAL_2025["BR"]),
        "ref_frota": c["frota"]["referencia"], "ano_ref_frota": c["frota"]["ano_referencia"],
        "encontrados": c["frota"]["encontrados"], "fonte_pop": c["populacao"]["fonte_populacao"].iloc[0],
        "mes_fipe": veic["mes_referencia"].iloc[0], "avisos_coleta": c["avisos_fipe"],
        "tem_combustivel": bool(comb), "ref_combustivel": comb["referencia"] if comb else None,
    }


def tabela_mapa(dados: dict, chave: str) -> pd.DataFrame:
    """As 27 UFs para o veículo escolhido."""
    return dados["base"][dados["base"]["chave"] == chave].reset_index(drop=True)


def tabela_faixas(dados: dict, uf: str, coluna: str = "indice_acessibilidade") -> pd.DataFrame:
    """Indicador por faixa de preço, nas linhas: UF escolhida, Brasil e mediana de cada região."""
    b, est = dados["base"], dados["est"].set_index("sigla_uf")
    if coluna in FAIXA_INDEPENDENTE:
        por_uf = est[[coluna]].rename(columns={coluna: "Todos"})
        brasil = (dados["renda_br"] if coluna == "renda_per_capita"
                  else est["frota_total"].sum() / est["populacao"].sum() * 1000)
        br = pd.Series({"Todos": brasil})
    elif coluna == "modelo_por_mil_hab":
        por_uf = b.groupby(["sigla_uf", "faixa"])["frota_modelo"].sum().unstack().div(est["populacao"], axis=0) * 1000
        br = b.groupby("faixa")["frota_modelo"].sum() / est["populacao"].sum() * 1000
    elif coluna in ("custo_combustivel_mensal", "pct_renda_combustivel"):
        por_uf = b.groupby(["sigla_uf", "faixa"])[coluna].mean().unstack()
        br = dados["veic"].groupby("faixa")["custo_br" if coluna == "custo_combustivel_mensal" else "pct_br"].mean()
    else:
        por_uf = b.groupby(["sigla_uf", "faixa"])[coluna].mean().unstack()
        br = dados["veic"].groupby("faixa")["preco_fipe"].mean() / dados["renda_br"]
    linhas = {est.loc[uf, "uf"]: por_uf.loc[uf], "Brasil": br}
    for regiao in REGIOES:
        linhas[regiao] = por_uf[est.loc[por_uf.index, "regiao"] == regiao].median()
    ordem = ["Todos"] if "Todos" in por_uf.columns else [f for f in coleta.ORDEM_FAIXAS if f in por_uf.columns]
    return pd.DataFrame(linhas).T.reindex(columns=ordem)


def marcas_uf(dados: dict, uf: str) -> pd.DataFrame:
    """Frota por marca na UF, somando os modelos do catálogo, da maior para a menor."""
    b = dados["base"]
    return (b[b["sigla_uf"] == uf].groupby("marca_cat", as_index=False)["frota_modelo"].sum()
            .rename(columns={"marca_cat": "marca", "frota_modelo": "frota"})
            .sort_values("frota", ascending=False, ignore_index=True))


def custos_uf(dados: dict, uf: str) -> pd.DataFrame:
    """Custo mensal de combustível dos veículos na UF, com o custo médio do Brasil."""
    b = dados["base"]
    colunas = ["chave", "faixa", "ano_modelo", "marca_cat", "combustivel", "kml",
               "custo_combustivel_mensal", "pct_renda_combustivel"]
    return b.loc[b["sigla_uf"] == uf, colunas].merge(dados["veic"][["chave", "custo_br"]], on="chave")


def validar(dados: dict) -> list[str]:
    """Problemas encontrados nos dados; lista vazia indica consistência."""
    est, base, erros = dados["est"], dados["base"], []
    n_veic = len(dados["veic"])
    if est["sigla_uf"].nunique() != 27:
        erros.append(f"UFs: {est['sigla_uf'].nunique()} (esperado 27)")
    if len(base) != 27 * n_veic or base.duplicated(["sigla_uf", "chave"]).any():
        erros.append(f"base com {len(base)} linhas (esperado {27 * n_veic}) ou duplicada")
    for col in ["renda_per_capita", "populacao", "frota_total", "preco_fipe", "indice_acessibilidade"]:
        vazios = base.loc[base[col].isna(), "sigla_uf"].unique().tolist()
        if vazios:
            erros.append(f"{col} ausente em {vazios}")
    if (base[["renda_per_capita", "populacao", "preco_fipe"]] <= 0).any().any():
        erros.append("renda, população ou preço <= 0")
    fora = est.loc[(est["veiculos_por_mil_hab"] < 150) | (est["veiculos_por_mil_hab"] > 1200), "sigla_uf"].tolist()
    if fora:
        erros.append(f"veículos por mil hab. fora de 150-1200 em {fora}")
    sem_frota = [k for k, g in base.groupby("chave") if g["frota_modelo"].sum() == 0]
    if sem_frota:
        erros.append(f"modelos sem frota encontrada (ajuste 'token' em VEICULOS): {sem_frota}")
    if dados["tem_combustivel"]:
        for col in ("preco_gasolina", "preco_diesel"):
            fora = est.loc[~est[col].between(3, 12), "sigla_uf"].tolist()
            if fora:
                erros.append(f"{col} fora de R$ 3-12 por litro em {fora}")
    if not set(est["regiao"]) <= set(REGIOES):
        erros.append(f"regiões inesperadas: {set(est['regiao']) - set(REGIOES)}")
    if dados["veic"]["mes_referencia"].nunique() != 1:
        erros.append("meses de referência da FIPE diferentes")
    return erros


def resumo(dados: dict) -> str:
    """Uma linha por veículo: preço e UFs menos e mais acessíveis."""
    linhas = []
    for chave, g in dados["base"].groupby("chave", sort=False):
        mais, menos = g.loc[g["indice_acessibilidade"].idxmax()], g.loc[g["indice_acessibilidade"].idxmin()]
        linhas.append(f"{chave:14s} R$ {g['preco_fipe'].iloc[0]:>9,.0f} | menos acessível {mais['sigla_uf']} "
                      f"{mais['indice_acessibilidade']:.1f} meses | mais acessível {menos['sigla_uf']} "
                      f"{menos['indice_acessibilidade']:.1f} meses")
    return "\n".join(linhas)


def main() -> int:
    """Executa a coleta e imprime o resumo e a validação no terminal."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--salvar-csv", action="store_true", help="grava dados/base_consolidada.csv")
    args = ap.parse_args()

    dados = montar(coleta.coletar_tudo())
    print("\nModelos encontrados na frota (Marca/Modelo -> veículos no país):")
    for chave, itens in dados["encontrados"].items():
        print(f"  {chave}: " + (", ".join(f"{n} ({q:,.0f})" for n, q in itens) or "NENHUM"))

    colunas = ["sigla_uf", "uf", "regiao", "renda_per_capita", "populacao", "frota_total", "veiculos_por_mil_hab"]
    if dados["tem_combustivel"]:
        colunas += ["preco_gasolina", "preco_diesel"]
    with pd.option_context("display.width", 200, "display.max_columns", None):
        print("\nIndicadores por estado:")
        print(dados["est"][colunas])
    print("\nResumo por veículo:")
    print(resumo(dados))
    if dados["avisos_coleta"]:
        print("\nAvisos da coleta:\n - " + "\n - ".join(dados["avisos_coleta"]))

    erros = validar(dados)
    print("\n" + ("Dados consistentes." if not erros else "Atenção:\n - " + "\n - ".join(erros)))
    if args.salvar_csv:
        destino = Path(__file__).resolve().parent / "dados"
        destino.mkdir(exist_ok=True)
        base = dados["base"]
        base[[c for c in COLUNAS_CSV if c in base]].to_csv(destino / "base_consolidada.csv", index=False, encoding="utf-8")
        print(f"Salvo em {destino / 'base_consolidada.csv'}")
    return 1 if erros else 0


if __name__ == "__main__":
    raise SystemExit(main())
