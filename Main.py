"""Aplicativo desktop: O Preço da Mobilidade no Brasil (execução: python Main.py)."""
from __future__ import annotations

import queue
import threading
import tkinter as tk
import traceback
from tkinter import messagebox, ttk
from typing import NamedTuple

import pandas as pd
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

import coleta
import tratamento
import visualizacoes as viz
from textos import COMO_LER, METODOLOGIA, moeda, numero

LARGURA_MIN, ALTURA_MIN = 1180, 1000
FUNDO, CARTAO, TEXTO, TEXTO_SUAVE, FONTE = "#f3f5f7", "#ffffff", "#17212b", "#607080", "Segoe UI"

INDICADORES = {
    "Meses de renda para comprar": ("indice_acessibilidade", "YlOrRd", 1, ""),
    "Renda per capita (R$)": ("renda_per_capita", "Greens", 0, "R$ "),
    "Veículos por mil habitantes (todos os tipos)": ("veiculos_por_mil_hab", "Blues", 0, ""),
    "Modelo por mil habitantes": ("modelo_por_mil_hab", "Blues", 1, ""),
}
INDICADORES_COMBUSTIVEL = {
    "Custo mensal de combustível (R$)": ("custo_combustivel_mensal", "Purples", 0, "R$ "),
    "Combustível: % da renda per capita": ("pct_renda_combustivel", "Oranges", 1, ""),
}


class Selecao(NamedTuple):
    """Estado, veículo e indicador escolhidos nos filtros."""
    dados: dict
    uf: str
    chave: str
    tabela: pd.DataFrame
    linha: pd.Series
    indicador: str


class Aplicativo:
    """Janela principal: filtros, cartões e três abas de análise."""

    def __init__(self, raiz: tk.Tk):
        self.raiz = raiz
        raiz.title("O Preço da Mobilidade no Brasil")
        largura, altura = min(1440, raiz.winfo_screenwidth() - 40), min(940, raiz.winfo_screenheight() - 90)
        raiz.geometry(f"{largura}x{altura}+10+10")
        raiz.minsize(700, 480)
        raiz.configure(bg=FUNDO)

        self.dados = None
        self.geoms = None
        self.ax_mapa = None
        self.uf_sob_mouse = None
        self.veiculo_atual = ""
        self.indicadores = dict(INDICADORES)
        self.fila: queue.Queue = queue.Queue()
        self.var_veiculo, self.var_uf = tk.StringVar(), tk.StringVar()
        self.var_indicador = tk.StringVar(value=next(iter(INDICADORES)))
        self.var_status = tk.StringVar(value="Coletando dados do IBGE, FIPE, Senatran e ANP (a primeira carga leva alguns minutos)...")
        self.textos: dict[str, tk.StringVar] = {}
        self.figuras: dict[str, Figure] = {}
        self.canvas_de: dict[str, FigureCanvasTkAgg] = {}
        self.dicas: dict[str, dict] = {}
        self.canvases: list[FigureCanvasTkAgg] = []

        self._estilo()
        self._tela()
        self._carregar()

    def _estilo(self):
        """Define cores e fontes dos widgets."""
        e = ttk.Style()
        try:
            e.theme_use("clam")
        except tk.TclError:
            pass
        e.configure("TFrame", background=FUNDO)
        e.configure("Cartao.TFrame", background=CARTAO)
        e.configure("TLabel", background=FUNDO, foreground="#263238", font=(FONTE, 10))
        e.configure("Titulo.TLabel", font=(FONTE, 22, "bold"), foreground=TEXTO)
        e.configure("Suave.TLabel", foreground=TEXTO_SUAVE)
        e.configure("Secao.TLabel", font=(FONTE, 13, "bold"))
        e.configure("CartaoRotulo.TLabel", background=CARTAO, foreground="#687783", font=(FONTE, 9))
        e.configure("CartaoValor.TLabel", background=CARTAO, foreground=TEXTO, font=(FONTE, 15, "bold"))
        e.configure("CartaoGrande.TLabel", background=CARTAO, foreground=TEXTO, font=(FONTE, 22, "bold"))
        e.configure("Legenda.TLabel", foreground=TEXTO_SUAVE, font=(FONTE, 9, "italic"))
        e.configure("TNotebook", background=FUNDO, borderwidth=0)
        e.configure("TNotebook.Tab", padding=(18, 9), font=(FONTE, 10, "bold"))

    def _cartao(self, pai, rotulo: str, chave: str, grande: bool = False) -> ttk.Frame:
        """Cartão com um rótulo e um valor atualizável."""
        self.textos[chave] = tk.StringVar(value="—")
        cartao = ttk.Frame(pai, style="Cartao.TFrame", padding=(14, 10 if grande else 8))
        ttk.Label(cartao, text=rotulo, style="CartaoRotulo.TLabel").pack(anchor="w")
        ttk.Label(cartao, textvariable=self.textos[chave],
                  style="CartaoGrande.TLabel" if grande else "CartaoValor.TLabel").pack(anchor="w")
        return cartao

    def _grafico(self, pai, nome: str, largura: float, altura: float, legenda: str, dica: bool = False) -> Figure:
        """Figura embutida, reutilizada a cada atualização, com a legenda 'como ler' abaixo."""
        fig = Figure(figsize=(largura, altura), dpi=100, facecolor="white")
        canvas = FigureCanvasTkAgg(fig, master=pai)
        canvas.get_tk_widget().pack(fill="both", expand=True)
        ttk.Label(pai, text=legenda, style="Legenda.TLabel", wraplength=560, justify="left").pack(anchor="w", pady=(2, 6))
        self.figuras[nome] = fig
        self.canvas_de[nome] = canvas
        self.canvases.append(canvas)
        if dica:
            fig.canvas.mpl_connect("motion_notify_event", lambda e, n=nome: self._mover_dica(n, e))
        return fig

    def _area_rolavel(self) -> ttk.Frame:
        """Moldura com barras de rolagem para janelas menores que o conteúdo."""
        cont = ttk.Frame(self.raiz)
        cont.pack(fill="both", expand=True)
        self.rolagem = tk.Canvas(cont, bg=FUNDO, highlightthickness=0)
        vert = ttk.Scrollbar(cont, orient="vertical", command=self.rolagem.yview)
        horiz = ttk.Scrollbar(cont, orient="horizontal", command=self.rolagem.xview)
        self.rolagem.configure(yscrollcommand=vert.set, xscrollcommand=horiz.set)
        vert.pack(side="right", fill="y")
        horiz.pack(side="bottom", fill="x")
        self.rolagem.pack(side="left", fill="both", expand=True)
        corpo = ttk.Frame(self.rolagem)
        janela = self.rolagem.create_window((0, 0), window=corpo, anchor="nw")

        def ajustar(e):
            self.rolagem.itemconfigure(janela, width=max(e.width, LARGURA_MIN), height=max(e.height, ALTURA_MIN))
            self.rolagem.configure(scrollregion=self.rolagem.bbox("all"))

        self.rolagem.bind("<Configure>", ajustar)
        self.raiz.bind_all("<MouseWheel>", lambda e: self.rolagem.yview_scroll(int(-e.delta / 120), "units"))
        self.raiz.bind_all("<Button-4>", lambda e: self.rolagem.yview_scroll(-1, "units"))
        self.raiz.bind_all("<Button-5>", lambda e: self.rolagem.yview_scroll(1, "units"))
        return corpo

    def _tela(self):
        """Monta rodapé, cabeçalho, filtros, cartões e abas."""
        rodape = ttk.Frame(self.raiz, padding=(22, 4, 22, 8))
        rodape.pack(side="bottom", fill="x")
        ttk.Label(rodape, textvariable=self.var_status, style="Suave.TLabel").pack(side="left")
        self.barra = ttk.Progressbar(rodape, mode="indeterminate", length=140)
        self.barra.pack(side="right")

        corpo = self._area_rolavel()
        self._cabecalho(corpo)
        self._filtros(corpo)
        self._resumo(corpo)
        self._abas(corpo)

    def _cabecalho(self, corpo):
        """Título, pergunta do projeto e botão de metodologia."""
        topo = ttk.Frame(corpo, padding=(22, 16, 22, 4))
        topo.pack(fill="x")
        ttk.Label(topo, text="O Preço da Mobilidade no Brasil", style="Titulo.TLabel").pack(side="left")
        ttk.Button(topo, text="Metodologia", command=self._metodologia).pack(side="right")
        ttk.Label(corpo, style="Suave.TLabel", padding=(22, 0, 22, 8),
                  text="O acesso econômico ao automóvel é proporcional à renda da população brasileira "
                       "ou existem diferenças significativas entre os estados?").pack(anchor="w")

    def _filtros(self, corpo):
        """Campos de veículo (com busca), estado e indicador do mapa."""
        filtros = ttk.Frame(corpo, padding=(22, 4, 22, 10))
        filtros.pack(fill="x")
        campos = (("veiculo", "Veículo:", self.var_veiculo, 38, ()),
                  ("estado", "Estado:", self.var_uf, 26, ()),
                  ("indicador", "Indicador do mapa:", self.var_indicador, 40, list(INDICADORES)))
        combos = {}
        for nome, rotulo, var, largura, valores in campos:
            ttk.Label(filtros, text=rotulo).pack(side="left", padx=(0, 6))
            combos[nome] = ttk.Combobox(filtros, textvariable=var, state="normal" if nome == "veiculo" else "readonly",
                                        width=largura, values=valores)
            combos[nome].pack(side="left", padx=(0, 18))
            combos[nome].bind("<<ComboboxSelected>>", self._atualizar)
        self.combo_veiculo, self.combo_estado, self.combo_indicador = combos["veiculo"], combos["estado"], combos["indicador"]
        self.combo_veiculo.bind("<KeyRelease>", self._buscar_veiculo)
        self.combo_veiculo.bind("<Return>", self._escolher_busca)
        self.combo_veiculo.bind("<FocusOut>", self._restaurar_veiculo)

    def _resumo(self, corpo):
        """Cartões com os números gerais do veículo escolhido."""
        cartoes = ttk.Frame(corpo, padding=(22, 0, 22, 10))
        cartoes.pack(fill="x")
        for rotulo, chave in (("Renda per capita — Brasil", "renda_br"), ("Preço FIPE do veículo", "preco"),
                              ("Meses de renda — Brasil", "indice_br"), ("Menos × mais acessível", "razao")):
            self._cartao(cartoes, rotulo, chave).pack(side="left", fill="x", expand=True, padx=(0, 10))

    def _abas(self, corpo):
        """Cria o caderno com as abas Mapa, Comparações e Combustível."""
        self.abas = ttk.Notebook(corpo)
        self.abas.pack(fill="both", expand=True, padx=22, pady=(0, 6))
        aba_mapa, aba_comp, self.aba_comb = (ttk.Frame(self.abas, padding=10) for _ in range(3))
        self.abas.add(aba_mapa, text="  Mapa e análise do estado  ")
        self.abas.add(aba_comp, text="  Comparações  ")
        self.abas.add(self.aba_comb, text="  Combustível  ")
        self._aba_mapa(aba_mapa)
        self._aba_comparacoes(aba_comp)
        self._aba_combustivel(self.aba_comb)

    def _aba_mapa(self, aba):
        """Mapa clicável, marcas do estado, números do estado e comparação entre veículos."""
        cima, baixo = ttk.Frame(aba), ttk.Frame(aba, padding=(0, 8, 0, 0))
        cima.pack(fill="both", expand=True)
        baixo.pack(fill="both", expand=True)

        mapa, marcas = ttk.Frame(cima), ttk.Frame(cima, padding=(16, 0, 0, 0))
        mapa.pack(side="left", fill="both", expand=True)
        marcas.pack(side="left", fill="both", expand=True)
        fig = self._grafico(mapa, "mapa", 6.6, 4.6, COMO_LER["mapa"])
        fig.canvas.mpl_connect("button_press_event", self._clicou_mapa)
        fig.canvas.mpl_connect("motion_notify_event", self._passou_mapa)
        self._grafico(marcas, "marcas", 5.6, 4.6, COMO_LER["marcas"], dica=True)

        esq, dir_ = ttk.Frame(baixo), ttk.Frame(baixo, padding=(16, 0, 0, 0))
        esq.pack(side="left", fill="y")
        dir_.pack(side="left", fill="both", expand=True)
        self.titulo_uf = tk.StringVar(value="Estado")
        ttk.Label(esq, textvariable=self.titulo_uf, style="Secao.TLabel").pack(anchor="w", pady=(0, 6))
        grade = ttk.Frame(esq)
        grade.pack(fill="x")
        itens = (("Renda per capita", "renda"), ("Meses de renda", "indice"), ("Posição em renda", "pos_renda"),
                 ("Posição em acessibilidade", "pos_acess"), ("Veículos por mil hab.", "veic_mil"),
                 ("Frota do modelo", "frota"), ("Modelo por mil hab.", "modelo_mil"), ("Recentes por mil hab.", "recente_mil"))
        for i, (rotulo, chave) in enumerate(itens):
            self._cartao(grade, rotulo, chave).grid(row=i // 2, column=i % 2, sticky="ew", padx=3, pady=3)
        grade.columnconfigure((0, 1), weight=1)
        self.texto_uf = tk.StringVar()
        ttk.Label(esq, textvariable=self.texto_uf, wraplength=560, justify="left").pack(anchor="w", pady=(8, 4))
        self._grafico(dir_, "veiculos", 7.4, 3.4, COMO_LER["veiculos"], dica=True)

    def _aba_comparacoes(self, aba):
        """Ranking dos estados, dispersão renda x frota e mapa de calor por faixa."""
        esq, dir_ = ttk.Frame(aba), ttk.Frame(aba, padding=(12, 0, 0, 0))
        esq.pack(side="left", fill="both", expand=True)
        dir_.pack(side="left", fill="both", expand=True)
        self._grafico(esq, "ranking", 6.4, 7.4, COMO_LER["ranking"], dica=True)
        self._grafico(dir_, "dispersao", 6.4, 3.4, COMO_LER["dispersao"])
        self.texto_corr = tk.StringVar()
        ttk.Label(dir_, textvariable=self.texto_corr, style="Suave.TLabel").pack(anchor="w")
        self._grafico(dir_, "faixas", 6.4, 3.2, COMO_LER["faixas"])

    def _aba_combustivel(self, aba):
        """Números grandes do custo de combustível, ranking dos estados e custo por veículo."""
        topo = ttk.Frame(aba)
        topo.pack(fill="x")
        for rotulo, chave in (("Preço do litro", "preco_litro"), ("Custo mensal de combustível", "custo_mes"),
                              ("Peso na renda per capita", "pct_renda"), ("Brasil (custo · peso)", "comb_br"),
                              ("Peso do estado (1º = menor)", "pos_comb")):
            self._cartao(topo, rotulo, chave, grande=True).pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.texto_comb = tk.StringVar()
        ttk.Label(aba, textvariable=self.texto_comb, style="Suave.TLabel", wraplength=1050, justify="left").pack(anchor="w", pady=8)

        graficos = ttk.Frame(aba)
        graficos.pack(fill="both", expand=True)
        esq, dir_ = ttk.Frame(graficos), ttk.Frame(graficos, padding=(12, 0, 0, 0))
        esq.pack(side="left", fill="both", expand=True)
        dir_.pack(side="left", fill="both", expand=True)
        self._grafico(esq, "ranking_comb", 6.0, 5.0, COMO_LER["ranking_comb"], dica=True)
        self._grafico(dir_, "custo_veiculos", 7.0, 5.0, COMO_LER["custo_veiculos"], dica=True)

    def _carregar(self):
        """Inicia a coleta em segundo plano."""
        self.barra.start(12)

        def tarefa():
            try:
                c = coleta.coletar_tudo()
                dados = tratamento.montar(c)
                dados["avisos"] = tratamento.validar(dados)
                est = dados["est"]
                dados["geoms"] = viz.preparar_geometrias(c["malha"], dict(zip(est["codarea"], est["sigla_uf"])))
                self.fila.put(("ok", dados))
            except Exception as erro:
                self.fila.put(("erro", erro))

        threading.Thread(target=tarefa, daemon=True).start()
        self.raiz.after(200, self._verificar_fila)

    def _verificar_fila(self):
        """Aguarda o resultado da coleta sem travar a janela."""
        try:
            tipo, resultado = self.fila.get_nowait()
        except queue.Empty:
            self.raiz.after(200, self._verificar_fila)
            return
        self.barra.stop()
        if tipo == "erro":
            self.var_status.set("Falha ao carregar os dados.")
            messagebox.showerror("Erro na coleta", f"Não foi possível carregar os dados.\n\n{resultado}")
        else:
            self._ao_carregar(resultado)

    def _ao_carregar(self, dados: dict):
        """Preenche filtros e status com os dados coletados e desenha a primeira tela."""
        self.dados, self.geoms = dados, dados["geoms"]
        veic = dados["veic"].assign(ordem=lambda x: x["faixa"].map(coleta.ORDEM_FAIXAS.index)).sort_values(["ordem", "preco_fipe"])
        self.chave_por_rotulo = {f"[{v.faixa}] {v.marca_cat} {v.chave} ({v.ano_modelo})": v.chave for v in veic.itertuples()}
        self.nome_uf = dict(zip(dados["est"]["sigla_uf"], dados["est"]["uf"]))
        self.combo_veiculo["values"] = list(self.chave_por_rotulo)
        self.var_veiculo.set(next(iter(self.chave_por_rotulo)))
        self.veiculo_atual = self.var_veiculo.get()
        if dados["tem_combustivel"]:
            self.indicadores.update(INDICADORES_COMBUSTIVEL)
            self.combo_indicador["values"] = list(self.indicadores)
        else:
            self.abas.hide(self.aba_comb)
        self.combo_estado["values"] = [self._rotulo_uf(s) for s in self.nome_uf]
        self.var_uf.set(self._rotulo_uf("SP"))

        avisos = dados["avisos"] + dados["avisos_coleta"]
        aviso = f" | {len(avisos)} aviso(s): veja em Metodologia" if avisos else ""
        comb = f" | ANP: {dados['ref_combustivel']}" if dados["tem_combustivel"] else ""
        self.var_status.set(f"FIPE: {dados['mes_fipe']} | Renda IBGE: 2025 | Frota Senatran: {dados['ref_frota']}{comb}{aviso}")
        self._atualizar()

    def _rotulo_uf(self, sigla: str) -> str:
        """Texto 'Nome (SIGLA)' usado no filtro de estado."""
        return f"{self.nome_uf[sigla]} ({sigla})"

    def _uf(self) -> str:
        """Sigla do estado selecionado."""
        return self.var_uf.get().rsplit("(", 1)[1].rstrip(")")

    def _buscar_veiculo(self, evento):
        """Filtra a lista de veículos pelo texto digitado."""
        if self.dados is None or evento.keysym in ("Return", "Up", "Down", "Tab", "Escape", "Left", "Right"):
            return
        txt = coleta.norm(self.var_veiculo.get())
        todos = list(self.chave_por_rotulo)
        self.combo_veiculo["values"] = [r for r in todos if txt in coleta.norm(r)] or todos

    def _escolher_busca(self, _evento=None):
        """Seleciona o primeiro veículo que casa com o texto digitado."""
        if self.dados is None:
            return
        txt = coleta.norm(self.var_veiculo.get())
        achados = [r for r in self.chave_por_rotulo if txt in coleta.norm(r)]
        if achados:
            self.var_veiculo.set(achados[0])
            self.combo_veiculo["values"] = list(self.chave_por_rotulo)
            self._atualizar()
        else:
            self.var_status.set(f"Nenhum veículo corresponde a '{self.var_veiculo.get()}'.")

    def _restaurar_veiculo(self, _evento=None):
        """Volta ao último veículo válido se o texto digitado não corresponde a nenhum."""
        if self.dados is not None and self.var_veiculo.get() not in self.chave_por_rotulo:
            self.var_veiculo.set(self.veiculo_atual)
            self.combo_veiculo["values"] = list(self.chave_por_rotulo)

    def _mover_dica(self, nome: str, evento):
        """Mostra a dica da coluna sob o mouse."""
        if viz.mostrar_dica(self.dicas.get(nome), evento):
            self.canvas_de[nome].draw_idle()

    def _passou_mapa(self, evento):
        """Troca o cursor para a mão sobre um estado."""
        if self.dados is None:
            return
        dentro = evento.inaxes is self.ax_mapa and evento.xdata is not None
        uf = viz.uf_no_ponto(self.geoms, evento.xdata, evento.ydata) if dentro else None
        if uf != self.uf_sob_mouse:
            self.uf_sob_mouse = uf
            self.canvases[0].get_tk_widget().configure(cursor="hand2" if uf else "")

    def _clicou_mapa(self, evento):
        """Seleciona o estado clicado no mapa."""
        if self.dados is None or evento.inaxes is not self.ax_mapa or evento.xdata is None:
            return
        uf = viz.uf_no_ponto(self.geoms, evento.xdata, evento.ydata)
        if uf:
            self.var_uf.set(self._rotulo_uf(uf))
            self._atualizar()

    def _metodologia(self):
        """Janela com fontes, método e avisos da coleta."""
        janela = tk.Toplevel(self.raiz)
        janela.title("Metodologia")
        janela.geometry("820x620")
        texto = tk.Text(janela, wrap="word", font=(FONTE, 10), padx=16, pady=12, relief="flat")
        avisos = (self.dados["avisos"] + self.dados["avisos_coleta"]) if self.dados else []
        texto.insert("1.0", METODOLOGIA + ("\n\nAVISOS DA COLETA\n- " + "\n- ".join(avisos) if avisos else ""))
        texto.configure(state="disabled")
        texto.pack(fill="both", expand=True)

    def _selecao(self) -> Selecao | None:
        """Lê os filtros; retorna None se os dados ainda não carregaram ou o veículo digitado é inválido."""
        if self.dados is None or self.var_veiculo.get() not in self.chave_por_rotulo:
            return None
        self.veiculo_atual = self.var_veiculo.get()
        chave, uf = self.chave_por_rotulo[self.veiculo_atual], self._uf()
        tabela = tratamento.tabela_mapa(self.dados, chave)
        return Selecao(self.dados, uf, chave, tabela, tabela[tabela["sigla_uf"] == uf].iloc[0], self.var_indicador.get())

    def _atualizar(self, _evento=None):
        """Atualiza textos e gráficos conforme os filtros."""
        sel = self._selecao()
        if sel is None:
            return
        self._atualizar_textos(sel)
        self._atualizar_graficos(sel)
        if sel.dados["tem_combustivel"]:
            self._atualizar_combustivel(sel)
        for canvas in self.canvases:
            canvas.draw_idle()

    def _atualizar_textos(self, sel: Selecao):
        """Cartões e textos das abas de mapa e comparações."""
        d, t, e = sel.dados, sel.tabela, sel.linha
        indice_br = e.preco_fipe / d["renda_br"]
        mais, menos = t.loc[t["indice_acessibilidade"].idxmax()], t.loc[t["indice_acessibilidade"].idxmin()]
        valores = {
            "renda_br": moeda(d["renda_br"]), "preco": moeda(e.preco_fipe), "indice_br": f"{numero(indice_br)} meses",
            "razao": f"{mais.indice_acessibilidade / menos.indice_acessibilidade:.1f}×  ({menos.sigla_uf} × {mais.sigla_uf})",
            "renda": moeda(e.renda_per_capita), "indice": f"{numero(e.indice_acessibilidade)} meses",
            "pos_renda": f"{e.pos_renda}º de 27", "pos_acess": f"{e.pos_acessibilidade}º de 27",
            "veic_mil": numero(e.veiculos_por_mil_hab, 0), "frota": numero(e.frota_modelo, 0),
            "modelo_mil": numero(e.modelo_por_mil_hab, 2), "recente_mil": numero(e.recente_por_mil_hab, 3),
        }
        for chave, valor in valores.items():
            self.textos[chave].set(valor)
        self.titulo_uf.set(f"{e.uf} — {e.regiao}")
        self.texto_uf.set(self._texto_estado(sel, indice_br))
        corr = t["renda_per_capita"].corr(t["modelo_por_mil_hab"])
        self.texto_corr.set(f"Correlação de Pearson: {corr:.2f}. Associação exploratória; não demonstra causalidade.")

    def _texto_estado(self, sel: Selecao, indice_br: float) -> str:
        """Frase-resumo do veículo no estado, com o combustível quando disponível."""
        t, e = sel.tabela, sel.linha
        dif = (e.indice_acessibilidade / indice_br - 1) * 100
        mediana = t.loc[t.regiao == e.regiao, "indice_acessibilidade"].median()
        texto = (f"Em {e.uf}, o {sel.chave} equivale a {numero(e.indice_acessibilidade)} meses de renda per capita: "
                 f"{abs(dif):.0f}% {'acima' if dif > 0 else 'abaixo'} da média nacional ({numero(indice_br)}). "
                 f"A mediana da região {e.regiao} é {numero(mediana)} meses.")
        if sel.dados["tem_combustivel"]:
            texto += (f" Rodando {numero(coleta.KM_POR_MES, 0)} km por mês, o combustível ({e.combustivel.lower()}, "
                      f"R$ {numero(e.preco_combustivel, 2)}/l) custa cerca de {moeda(e.custo_combustivel_mensal)} por mês, "
                      f"{numero(e.pct_renda_combustivel)}% da renda per capita.")
        return texto

    def _atualizar_graficos(self, sel: Selecao):
        """Redesenha os gráficos das abas de mapa e comparações."""
        d, uf, t, e = sel.dados, sel.uf, sel.tabela, sel.linha
        coluna, paleta, casas, prefixo = self.indicadores[sel.indicador]
        por_veiculo = (d["base"].loc[d["base"]["sigla_uf"] == uf, ["chave", "faixa", "ano_modelo", "marca_cat", "indice_acessibilidade", "preco_fipe"]]
                       .rename(columns={"indice_acessibilidade": "meses_uf"})
                       .assign(meses_br=lambda x: x["preco_fipe"] / d["renda_br"]))

        self.ax_mapa = self._desenhar("mapa", lambda fig: viz.desenhar_mapa(fig, t, self.geoms, coluna, sel.indicador, paleta, uf))
        self.dicas["veiculos"] = self._desenhar("veiculos", lambda fig: viz.desenhar_barras_veiculos(fig, por_veiculo, e.uf))
        self.dicas["marcas"] = self._desenhar("marcas", lambda fig: viz.desenhar_marcas(fig, tratamento.marcas_uf(d, uf), e.uf))
        self.dicas["ranking"] = self._desenhar("ranking", lambda fig: viz.desenhar_ranking(
            fig, t, "indice_acessibilidade", "Meses de renda per capita", uf))
        self._desenhar("dispersao", lambda fig: viz.desenhar_dispersao(
            fig, t, "renda_per_capita", "modelo_por_mil_hab", "Renda per capita (R$)", f"{sel.chave} por mil habitantes", uf))
        self._desenhar("faixas", lambda fig: viz.desenhar_faixas(
            fig, tratamento.tabela_faixas(d, uf, coluna), e.uf, sel.indicador, paleta, casas, prefixo))

    def _atualizar_combustivel(self, sel: Selecao):
        """Cartões, texto e gráficos da aba de combustível."""
        d, uf, t, e = sel.dados, sel.uf, sel.tabela, sel.linha
        br = d["veic"].set_index("chave").loc[sel.chave]
        posicao = int(t["pct_renda_combustivel"].rank(method="min")[t["sigla_uf"] == uf].iloc[0])
        valores = {
            "preco_litro": f"R$ {numero(e.preco_combustivel, 2)}", "custo_mes": moeda(e.custo_combustivel_mensal),
            "pct_renda": f"{numero(e.pct_renda_combustivel)}%", "comb_br": f"{moeda(br.custo_br)} · {numero(br.pct_br)}%",
            "pos_comb": f"{posicao}º de 27",
        }
        for chave, valor in valores.items():
            self.textos[chave].set(valor)
        litros = coleta.KM_POR_MES / e.kml
        self.texto_comb.set(f"{sel.chave} em {e.uf}: {e.combustivel.lower()} a R$ {numero(e.preco_combustivel, 2)} por litro, "
                            f"consumo de {numero(e.kml)} km/l e {numero(coleta.KM_POR_MES, 0)} km por mês "
                            f"({numero(litros, 0)} litros por mês).")
        self.dicas["ranking_comb"] = self._desenhar("ranking_comb", lambda fig: viz.desenhar_ranking(
            fig, t, "pct_renda_combustivel", "% da renda per capita", uf))
        self.dicas["custo_veiculos"] = self._desenhar("custo_veiculos", lambda fig: viz.desenhar_custo_veiculos(
            fig, tratamento.custos_uf(d, uf), e.uf, coleta.KM_POR_MES))

    def _desenhar(self, nome: str, desenho):
        """Desenha um gráfico isolado; se falhar, mostra o erro no próprio quadro sem afetar os demais."""
        fig = self.figuras[nome]
        try:
            return desenho(fig)
        except Exception as erro:
            traceback.print_exc()
            fig.clear()
            fig.text(0.5, 0.5, f"Não foi possível desenhar este gráfico.\n{type(erro).__name__}: {erro}",
                     ha="center", va="center", wrap=True, fontsize=9, color="#b00020")
            return None


def main():
    """Abre a janela principal."""
    raiz = tk.Tk()
    Aplicativo(raiz)
    raiz.mainloop()


if __name__ == "__main__":
    main()