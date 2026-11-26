"""Coleta de dados via requests, em memória: IBGE, FIPE, Senatran e ANP."""
from __future__ import annotations

import datetime
import io
import re
import time
import unicodedata
import zipfile

import pandas as pd
import requests

TIMEOUT = 30
CHUNK = 500_000
KM_POR_MES = 1000
MAX_ANOS_TESTADOS = 12
MAX_VERSOES = 15

RENDA_NOMINAL_2025 = {
    "BR": 2316,
    "RO": 1991, "AC": 1392, "AM": 1484, "RR": 1878, "PA": 1420, "AP": 1697, "TO": 2036,
    "MA": 1219, "PI": 1546, "CE": 1390, "RN": 1819, "PB": 1543, "PE": 1600, "AL": 1422, "SE": 1697, "BA": 1465,
    "MG": 2353, "ES": 2249, "RJ": 2794, "SP": 2956,
    "PR": 2762, "SC": 2809, "RS": 2839,
    "MS": 2454, "MT": 2335, "GO": 2407, "DF": 4538,
}

BANDAS = {"Popular": (0, 65_000), "Média": (65_000, 160_000), "Alta": (160_000, float("inf"))}
ORDEM_FAIXAS = list(BANDAS)


def _v(chave, faixa, marca, termos, excluir="", token=None, sen_excluir="", kml=12.0, diesel=False):
    """Veículo do catálogo: termos/excluir casam o nome na FIPE, token e sen_excluir casam na Senatran."""
    return {"chave": chave, "faixa": faixa, "marca": marca, "termos": termos.split("|"),
            "excluir": [x for x in excluir.split("|") if x], "token": token or chave.lower(),
            "sen_excluir": [x for x in sen_excluir.split("|") if x],
            "kml": kml, "combustivel": "Diesel" if diesel else "Gasolina"}


VEICULOS = [
    _v("Gol", "Popular", "Volkswagen", "gol|1.0", "voyage", kml=13.0),
    _v("Onix", "Popular", "Chevrolet", "onix|1.0", "plus|turbo", sen_excluir="plus", kml=13.5),
    _v("HB20", "Popular", "Hyundai", "hb20|1.0", "turbo", kml=13.5),
    _v("Mobi", "Popular", "Fiat", "mobi|like", "like on", kml=14.5),
    _v("Kwid", "Popular", "Renault", "kwid|zen", kml=14.5),
    _v("Uno", "Popular", "Fiat", "uno|1.0", kml=12.5),
    _v("Palio", "Popular", "Fiat", "palio|1.0", "weekend|adventure|sporting|essence|1.4", sen_excluir="weekend", kml=12.5),
    _v("Ka", "Popular", "Ford", "ka|1.0", "sedan", kml=13.0),
    _v("Sandero", "Popular", "Renault", "sandero|1.0", kml=12.5),
    _v("Argo", "Popular", "Fiat", "argo|1.0", kml=13.0),
    _v("Polo", "Média", "Volkswagen", "polo|1.0", kml=13.5),
    _v("T-Cross", "Média", "Volkswagen", "t-cross|200", kml=12.5),
    _v("Creta", "Média", "Hyundai", "creta", "n line", kml=11.5),
    _v("Tracker", "Média", "Chevrolet", "tracker", kml=12.0),
    _v("Kicks", "Média", "Nissan", "kicks", kml=11.5),
    _v("Nivus", "Média", "Volkswagen", "nivus", kml=13.0),
    _v("Pulse", "Média", "Fiat", "pulse", "abarth", sen_excluir="abarth", kml=12.0),
    _v("Strada", "Média", "Fiat", "strada", kml=11.5),
    _v("Renegade", "Média", "Jeep", "renegade", "diesel", kml=10.5),
    _v("Corolla", "Média", "Toyota", "corolla|2.0", "hybrid|hibrido|cross", sen_excluir="cross", kml=11.5),
    _v("Hilux", "Alta", "Toyota", "hilux", "sw4", sen_excluir="sw4", kml=9.0, diesel=True),
    _v("Ranger", "Alta", "Ford", "ranger", kml=9.0, diesel=True),
    _v("S10", "Alta", "Chevrolet", "s10", kml=9.0, diesel=True),
    _v("Compass", "Alta", "Jeep", "compass", "4xe", kml=10.5),
    _v("Corolla Cross", "Alta", "Toyota", "corolla cross", kml=11.5),
    _v("Taos", "Alta", "Volkswagen", "taos", kml=12.0),
    _v("Amarok", "Alta", "Volkswagen", "amarok", kml=9.5, diesel=True),
    _v("Commander", "Alta", "Jeep", "commander", kml=10.0),
    _v("SW4", "Alta", "Toyota", "sw4", kml=9.0, diesel=True),
    _v("Equinox", "Alta", "Chevrolet", "equinox", kml=10.5),
]

LOCALIDADES = "https://servicodados.ibge.gov.br/api/v1/localidades/estados"
MALHAS = "https://servicodados.ibge.gov.br/api/{v}/malhas/paises/BR"
AGREGADOS = "https://servicodados.ibge.gov.br/api/v3/agregados"
POPULACAO = [("6579", "9324", "-1", "Estimativa populacional"), ("4714", "93", "2022", "Censo 2022")]
FIPE = "https://fipe.parallelum.com.br/api/v2"
CKAN = "https://dados.transportes.gov.br/api/3/action/package_show"
CKAN_ID = "registro-nacional-de-veiculos-automotores-renavam"
ANP = "https://www.gov.br/anp/pt-br/centrais-de-conteudo/dados-abertos/arquivos/shpc/dsan/{ano}/{mes:02d}-{arq}.csv"
MESES = ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro"]


def norm(txt) -> str:
    """Texto em minúsculas, sem acentos e sem espaços repetidos."""
    txt = unicodedata.normalize("NFKD", str(txt)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", txt).strip().lower()


def get_json(url: str, params: dict | None = None, tentativas: int = 4):
    """GET com novas tentativas e espera crescente."""
    erro = None
    for i in range(tentativas):
        try:
            r = requests.get(url, params=params, timeout=TIMEOUT)
            if r.status_code == 429:
                erro = RuntimeError("429 (limite de requisições)")
                time.sleep(5 * (i + 1))
                continue
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as e:
            erro = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"Falha ao consultar {url}: {erro}")


def _baixar(url: str) -> io.BytesIO:
    """Baixa um arquivo para a memória, mostrando o progresso."""
    buf = io.BytesIO()
    with requests.get(url, stream=True, timeout=(30, 300)) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length", 0))
        for parte in r.iter_content(chunk_size=1 << 20):
            buf.write(parte)
            print(f"\r  baixando: {buf.tell() / 1e6:,.0f} de {total / 1e6:,.0f} MB", end="", flush=True)
    print()
    buf.seek(0)
    return buf


def _formato_csv(amostra: bytes) -> dict:
    """Codificação e separador de um CSV, a partir dos primeiros bytes."""
    try:
        amostra.decode("utf-8")
        enc = "utf-8"
    except UnicodeDecodeError as erro:
        enc = "utf-8" if erro.start >= len(amostra) - 3 else "latin-1"
    return {"sep": ";" if amostra.count(b";") >= amostra.count(b",") else ",", "encoding": enc, "dtype": str}


def _coluna(colunas: list[str], *candidatos: str) -> str:
    """Nome original da primeira coluna que combina com algum candidato."""
    chaves = {norm(c).replace(" ", "_"): c for c in colunas}
    for cand in candidatos:
        achada = next((orig for k, orig in chaves.items() if k == cand or k.startswith(cand)), None)
        if achada:
            return achada
    raise RuntimeError(f"Coluna {candidatos} não encontrada em {colunas}")


def _somar(destino: dict, serie: pd.Series) -> None:
    """Acumula uma série em um dicionário de totais."""
    for k, v in serie.items():
        destino[k] = destino.get(k, 0) + v


def _mapa_ufs(ufs: pd.DataFrame) -> dict:
    """Nome normalizado ou sigla (minúscula) -> sigla da UF."""
    return {**{norm(n): s for n, s in zip(ufs["uf"], ufs["sigla_uf"])}, **{s.lower(): s for s in ufs["sigla_uf"]}}


def _somar_por_sigla(dados: dict, mapa: dict) -> dict:
    """Soma valores indexados por nome bruto de UF em totais por sigla."""
    saida = {}
    for uf, valor in dados.items():
        sigla = mapa.get(norm(uf))
        if sigla:
            saida[sigla] = saida.get(sigla, 0) + valor
    return saida


def coletar_ufs() -> pd.DataFrame:
    """As 27 UFs com código IBGE, sigla, nome e região."""
    dados = get_json(LOCALIDADES, {"orderBy": "nome"})
    df = pd.DataFrame(
        {"codigo_ibge": int(e["id"]), "sigla_uf": e["sigla"], "uf": e["nome"], "regiao": e["regiao"]["nome"]}
        for e in dados
    ).sort_values("codigo_ibge", ignore_index=True)
    if len(df) != 27:
        raise RuntimeError(f"Esperava 27 UFs, recebi {len(df)}")
    return df


def coletar_malha() -> dict:
    """GeoJSON das 27 UFs (properties.codarea = código IBGE)."""
    erro = None
    for versao in ("v3", "v4"):
        for qualidade in ("intermediaria", "minima"):
            try:
                geo = get_json(MALHAS.format(v=versao), {"intrarregiao": "UF", "qualidade": qualidade,
                                                         "formato": "application/vnd.geo+json"}, tentativas=1)
                if len(geo.get("features", [])) == 27:
                    return geo
            except RuntimeError as e:
                erro = e
    raise RuntimeError(f"Não consegui a malha das UFs: {erro}")


def coletar_populacao(ufs: pd.DataFrame) -> pd.DataFrame:
    """População por UF: estimativa mais recente, ou Censo 2022 se falhar."""
    erro = None
    for tabela, variavel, periodo, nome in POPULACAO:
        try:
            dados = get_json(f"{AGREGADOS}/{tabela}/periodos/{periodo}/variaveis/{variavel}", {"localidades": "N3[all]"})
            linhas = []
            for s in dados[0]["resultados"][0]["series"]:
                ano, valor = list(s["serie"].items())[-1]
                linhas.append({"codigo_ibge": int(s["localidade"]["id"]), "populacao": pd.to_numeric(valor, errors="coerce"), "ano": ano})
            df = ufs[["codigo_ibge", "sigla_uf"]].merge(pd.DataFrame(linhas), on="codigo_ibge", how="left")
            if df["populacao"].notna().all():
                df["fonte_populacao"] = f"IBGE {nome} ({df['ano'].iloc[0]})"
                return df[["sigla_uf", "populacao", "fonte_populacao"]]
        except (RuntimeError, KeyError, IndexError) as e:
            erro = e
    raise RuntimeError(f"Não consegui a população por UF: {erro}")


def _fipe(caminho: str):
    """Consulta a API da FIPE respeitando o limite de requisições."""
    time.sleep(0.4)
    return get_json(f"{FIPE}{caminho}")


def _casa(nome: str, termo: str) -> bool:
    """Indica se o termo aparece como palavra ou expressão inteira no nome."""
    return re.search(rf"(?<![a-z0-9]){re.escape(norm(termo))}(?![a-z0-9])", norm(nome)) is not None


def classificar(preco: float) -> str:
    """Faixa de preço (Popular, Média ou Alta)."""
    return next(f for f, (lo, hi) in BANDAS.items() if lo <= preco < hi)


def _preco(base: str, codigo_ano: str) -> dict:
    """Preço FIPE de um modelo em um ano-modelo."""
    d = _fipe(f"{base}/years/{codigo_ano}")
    return {"codigo_fipe": d["codeFipe"], "marca": d["brand"], "modelo": d["model"], "ano_modelo": int(d["modelYear"]),
            "preco_fipe": float(re.sub(r"[^\d,]", "", d["price"]).replace(",", ".")),
            "mes_referencia": str(d["referenceMonth"]).strip()}


def _achar_versoes(cfg: dict, marca: dict, modelos_por_marca: dict) -> list[dict]:
    """Modelos da marca cujo nome casa com os termos do veículo."""
    codigo = marca["code"]
    if codigo not in modelos_por_marca:
        modelos_por_marca[codigo] = _fipe(f"/cars/brands/{codigo}/models")
    achados = [m for m in modelos_por_marca[codigo]
               if all(_casa(m["name"], t) for t in cfg["termos"]) and not any(_casa(m["name"], x) for x in cfg["excluir"])]
    if not achados:
        raise RuntimeError(f"nenhum modelo casa com {cfg['termos']} (exceto {cfg['excluir']})")
    return achados


def _anos_do_modelo(codigo_marca: str, codigo_modelo: str) -> dict:
    """Ano-modelo -> código do ano na FIPE (ignora zero km)."""
    anos = {}
    for a in _fipe(f"/cars/brands/{codigo_marca}/models/{codigo_modelo}/years"):
        ano = str(a["code"]).split("-")[0]
        if ano.isdigit() and ano != "32000":
            anos.setdefault(int(ano), a["code"])
    return anos


def _escolher_versao(marca: dict, achados: list[dict]) -> tuple[dict, dict, int]:
    """Versão de nome mais curto entre as de ano-modelo mais recente: (modelo, anos, ano mais novo)."""
    candidatos = sorted(achados, key=lambda m: len(m["name"]))[:MAX_VERSOES]
    anos_de = {m["code"]: anos for m in candidatos if (anos := _anos_do_modelo(marca["code"], m["code"]))}
    if not anos_de:
        raise RuntimeError(f"{candidatos[0]['name']} sem ano-modelo na FIPE")
    mais_novo = max(max(anos) for anos in anos_de.values())
    modelo = next(m for m in candidatos if m["code"] in anos_de and max(anos_de[m["code"]]) == mais_novo)
    return modelo, anos_de[modelo["code"]], mais_novo


def _melhor_preco(base: str, anos: dict, faixa: str) -> dict:
    """Preço do ano mais novo que cabe na faixa prevista (ou o mais próximo dela)."""
    lo, hi = BANDAS[faixa]
    melhor = None
    for ano in sorted(anos, reverse=True)[:MAX_ANOS_TESTADOS]:
        d = _preco(base, anos[ano])
        p = d["preco_fipe"]
        distancia = 0 if lo <= p < hi else (p - hi if p >= hi else lo - p)
        if melhor is None or distancia < melhor[0]:
            melhor = (distancia, d)
        if p < hi:
            break
    return melhor[1]


def _coletar_veiculo(cfg: dict, marcas: list, modelos_por_marca: dict) -> tuple[dict, str | None]:
    """Preço FIPE de um veículo do catálogo e um aviso se várias versões casaram."""
    alvo = norm(cfg["marca"])
    marca = next((m for m in marcas if alvo in norm(m["name"])), None)
    if marca is None:
        raise RuntimeError(f"marca '{cfg['marca']}' não encontrada na FIPE")
    achados = _achar_versoes(cfg, marca, modelos_por_marca)
    modelo, anos, mais_novo = _escolher_versao(marca, achados)
    aviso = (f"{cfg['chave']}: {len(achados)} versões casam; usada '{modelo['name']}' (ano mais recente {mais_novo})"
             if len(achados) > 1 else None)
    preco = _melhor_preco(f"/cars/brands/{marca['code']}/models/{modelo['code']}", anos, cfg["faixa"])
    return {**preco, "chave": cfg["chave"], "marca_cat": cfg["marca"], "faixa_prevista": cfg["faixa"],
            "kml": cfg["kml"], "combustivel": cfg["combustivel"], "faixa": classificar(preco["preco_fipe"])}, aviso


def coletar_veiculos() -> tuple[pd.DataFrame, list[str]]:
    """Preços FIPE do catálogo e a lista de avisos (modelos não coletados, versões ambíguas, faixa diferente)."""
    marcas = _fipe("/cars/brands")
    modelos_por_marca: dict = {}
    linhas, avisos = [], []
    for i, cfg in enumerate(VEICULOS, 1):
        try:
            linha, aviso = _coletar_veiculo(cfg, marcas, modelos_por_marca)
        except RuntimeError as e:
            avisos.append(f"{cfg['chave']}: não coletado ({e})")
            continue
        linhas.append(linha)
        if aviso:
            avisos.append(aviso)
        if linha["faixa"] != linha["faixa_prevista"]:
            avisos.append(f"{cfg['chave']}: previsto '{linha['faixa_prevista']}', mas o preço R$ {linha['preco_fipe']:,.0f} "
                          f"({linha['ano_modelo']}) é da faixa '{linha['faixa']}'")
        print(f"\r  FIPE: {i}/{len(VEICULOS)}", end="", flush=True)
    print()
    if not linhas:
        raise RuntimeError("Nenhum veículo coletado na FIPE:\n - " + "\n - ".join(avisos))
    return pd.DataFrame(linhas), avisos


def _zips_frota() -> list[dict]:
    """ZIPs mensais de frota por UF, município, marca e modelo, do mais recente ao mais antigo."""
    recursos = []
    for r in get_json(CKAN, {"id": CKAN_ID})["result"]["resources"]:
        n = norm(r.get("url", ""))
        m = re.search(r"_(" + "|".join(MESES) + r")_(\d{4})", n)
        if m and "frota_por_uf_municipio_marca_e_modelo" in n and n.endswith(".zip"):
            recursos.append({"url": r["url"], "mes": m.group(1), "ano": int(m.group(2)),
                             "ordem": int(m.group(2)) * 12 + MESES.index(m.group(1))})
    return sorted(recursos, key=lambda r: -r["ordem"])


def _padroes_frota() -> tuple[dict, str]:
    """Regex de cada veículo na coluna Marca/Modelo e o filtro geral usado para descartar linhas."""
    padroes = {v["chave"]: (re.compile(rf"(?:^|[/ ]){re.escape(v['token'])}(?![a-z0-9])"), v["sen_excluir"]) for v in VEICULOS}
    return padroes, "|".join(re.escape(v["token"]) for v in VEICULOS)


def _acumular_frota(bloco: pd.DataFrame, colunas: tuple, padroes: dict, token: str, ano_ref: int, acum: dict) -> None:
    """Soma a frota total e a de cada modelo de um bloco do arquivo."""
    c_uf, c_qtd, c_ano, c_mm = colunas
    qtd = pd.to_numeric(bloco[c_qtd], errors="coerce").fillna(0)
    _somar(acum["total"], qtd.groupby(bloco[c_uf]).sum())
    mm = bloco[c_mm].fillna("").str.lower()
    sel = mm.str.contains(token, regex=True)
    if not sel.any():
        return
    sub = pd.DataFrame({"uf": bloco.loc[sel, c_uf], "mm": mm[sel], "q": qtd[sel], "orig": bloco.loc[sel, c_mm],
                        "rec": pd.to_numeric(bloco.loc[sel, c_ano], errors="coerce") >= ano_ref - 1})
    for chave, (regex, excluir) in padroes.items():
        ok = sub["mm"].str.contains(regex)
        for t in excluir:
            ok &= ~sub["mm"].str.contains(t, regex=False)
        s = sub[ok]
        if s.empty:
            continue
        _somar(acum["modelos"][chave], s.groupby("uf")["q"].sum())
        _somar(acum["recentes"][chave], s[s["rec"]].groupby("uf")["q"].sum())
        _somar(acum["vistos"][chave], s.groupby("orig")["q"].sum())


def _ler_frota(zip_mem: io.BytesIO, ano_ref: int, ufs: pd.DataFrame) -> dict:
    """Frota total por UF e frota (total e recente) de cada modelo do catálogo."""
    padroes, token = _padroes_frota()
    acum = {"total": {}, **{k: {c: {} for c in padroes} for k in ("modelos", "recentes", "vistos")}}

    with zipfile.ZipFile(zip_mem) as z:
        alvo = next((i for i in z.infolist() if i.filename.lower().endswith((".csv", ".txt"))), None)
        if alvo is None:
            raise RuntimeError(f"Nenhum CSV/TXT no ZIP: {[i.filename for i in z.infolist()]}")
        with z.open(alvo) as f:
            leitura = _formato_csv(f.read(4096))
        with z.open(alvo) as f:
            cab = list(pd.read_csv(f, nrows=0, **leitura).columns)
        colunas = (_coluna(cab, "uf"), _coluna(cab, "qtd", "quantidade"), _coluna(cab, "ano"), _coluna(cab, "marca_modelo", "modelo"))
        with z.open(alvo) as f:
            for i, bloco in enumerate(pd.read_csv(f, usecols=list(colunas), chunksize=CHUNK, **leitura)):
                _acumular_frota(bloco, colunas, padroes, token, ano_ref, acum)
                print(f"\r  linhas lidas: ~{(i + 1) * CHUNK:,}", end="", flush=True)
    print()

    mapa = _mapa_ufs(ufs)
    total = _somar_por_sigla(acum["total"], mapa)
    linhas = []
    for chave in padroes:
        tot, rec = _somar_por_sigla(acum["modelos"][chave], mapa), _somar_por_sigla(acum["recentes"][chave], mapa)
        linhas += [{"sigla_uf": u, "chave": chave, "frota_modelo": q, "frota_modelo_recente": rec.get(u, 0)} for u, q in tot.items()]
    return {
        "total": pd.DataFrame({"sigla_uf": list(total), "frota_total": list(total.values())}),
        "modelos": pd.DataFrame(linhas, columns=["sigla_uf", "chave", "frota_modelo", "frota_modelo_recente"]),
        "encontrados": {k: sorted(v.items(), key=lambda kv: -kv[1])[:5] for k, v in acum["vistos"].items()},
    }


def coletar_frota(ufs: pd.DataFrame) -> dict:
    """Frota do arquivo mais recente da Senatran (tenta os três últimos)."""
    zips = _zips_frota()
    if not zips:
        raise RuntimeError("Nenhum ZIP de frota encontrado no portal de dados do Ministério dos Transportes.")
    erro = None
    for z in zips[:3]:
        try:
            print(f"Frota Senatran: {z['mes']}/{z['ano']}")
            frota = _ler_frota(_baixar(z["url"]), z["ano"], ufs)
            if frota["total"]["sigla_uf"].nunique() == 27:
                return {**frota, "referencia": f"{z['mes']}/{z['ano']}", "ano_referencia": z["ano"]}
            erro = RuntimeError(f"{z['mes']}/{z['ano']}: só {frota['total']['sigla_uf'].nunique()} UFs reconhecidas")
        except (RuntimeError, zipfile.BadZipFile, requests.RequestException) as e:
            erro = e
            print(f"  ! falhou: {e}")
    raise RuntimeError(f"Não consegui ler a frota da Senatran: {erro}")


def _meses_recentes(n: int = 6):
    """Gera (ano, mês) do mês atual para trás."""
    ano, mes = datetime.date.today().year, datetime.date.today().month
    for _ in range(n):
        yield ano, mes
        ano, mes = (ano - 1, 12) if mes == 1 else (ano, mes - 1)


def _selecionar_gasolina(produto: pd.Series) -> pd.Series:
    """Linhas de gasolina comum (exclui aditivada)."""
    return produto.str.contains("gasolina") & ~produto.str.contains("aditivada")


def _selecionar_diesel(produto: pd.Series) -> pd.Series:
    """Linhas de diesel S-10."""
    return produto.str.contains("diesel") & produto.str.replace("-", "", regex=False).str.contains("s10")


def _ler_precos_anp(buf: io.BytesIO, selecionar, mapa: dict) -> dict:
    """Preço médio de venda por sigla de UF em um arquivo mensal da ANP."""
    leitura = _formato_csv(buf.read(4096))
    buf.seek(0)
    cab = list(pd.read_csv(buf, nrows=0, **leitura).columns)
    buf.seek(0)
    c_uf, c_prod, c_val = _coluna(cab, "estado"), _coluna(cab, "produto"), _coluna(cab, "valor_de_venda", "valor_venda", "preco")
    soma, contagem = {}, {}
    for bloco in pd.read_csv(buf, usecols=[c_uf, c_prod, c_val], chunksize=CHUNK, **leitura):
        bloco = bloco[selecionar(bloco[c_prod].fillna("").map(norm))]
        preco = pd.to_numeric(bloco[c_val].str.replace(",", ".", regex=False), errors="coerce")
        _somar(soma, preco.groupby(bloco[c_uf]).sum())
        _somar(contagem, preco.groupby(bloco[c_uf]).count())
    soma, contagem = _somar_por_sigla(soma, mapa), _somar_por_sigla(contagem, mapa)
    return {uf: soma[uf] / contagem[uf] for uf in soma if contagem[uf]}


def _preco_medio_uf(arquivo: str, selecionar, mapa: dict) -> tuple[pd.DataFrame, str]:
    """Preço médio por UF no mês mais recente, completado por meses anteriores se faltar alguma UF."""
    por_uf, referencia, erro = {}, None, None
    for ano, mes in _meses_recentes():
        try:
            medias = _ler_precos_anp(_baixar(ANP.format(ano=ano, mes=mes, arq=arquivo)), selecionar, mapa)
        except (requests.RequestException, RuntimeError, ValueError) as e:
            erro = e
            continue
        referencia = referencia or f"{mes:02d}/{ano}"
        for uf, preco in medias.items():
            por_uf.setdefault(uf, preco)
        if len(por_uf) == 27:
            break
    if len(por_uf) < 27:
        raise RuntimeError(f"ANP ({arquivo}): só {len(por_uf)} UFs com preço. Último erro: {erro}")
    return pd.DataFrame({"sigla_uf": list(por_uf), "preco": list(por_uf.values())}), referencia


def coletar_combustiveis(ufs: pd.DataFrame) -> dict:
    """Preço médio da gasolina comum e do diesel S-10 por UF (ANP)."""
    mapa = _mapa_ufs(ufs)
    gasolina, referencia = _preco_medio_uf("gasolina-etanol", _selecionar_gasolina, mapa)
    diesel, _ = _preco_medio_uf("diesel-gnv", _selecionar_diesel, mapa)
    return {"gasolina": gasolina, "diesel": diesel, "referencia": referencia}


def coletar_tudo() -> dict:
    """Coleta todas as fontes; sem a ANP o restante continua disponível (combustiveis = None)."""
    print("[1/6] UFs (IBGE)")
    ufs = coletar_ufs()
    print("[2/6] Preços (FIPE)")
    veiculos, avisos_fipe = coletar_veiculos()
    print("[3/6] Malha dos estados (IBGE)")
    malha = coletar_malha()
    print("[4/6] População (IBGE)")
    populacao = coletar_populacao(ufs)
    print("[5/6] Frota (Senatran)")
    frota = coletar_frota(ufs)
    print("[6/6] Combustíveis (ANP)")
    try:
        combustiveis = coletar_combustiveis(ufs)
    except RuntimeError as e:
        combustiveis = None
        avisos_fipe.append(f"Combustíveis (ANP) indisponíveis: {e}")
    return {"ufs": ufs, "veiculos": veiculos, "malha": malha, "populacao": populacao, "frota": frota,
            "avisos_fipe": avisos_fipe, "combustiveis": combustiveis}
