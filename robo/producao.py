"""Quadro "Produção por equipe": OS fechadas no mês por equipe (mesma base do IPA),
no prazo x fora, executadas x não executadas, produção por dia e materiais
incluídos x retirados. O site monta o quadro com filtros por turno e por equipe.

Supervisores dos turnos: ajuste SUPERVISORES abaixo (turno = prefixo da equipe).
"""
import pandas as pd

SUPERVISORES = {
    "Turno 1": "Bruno",
    "Turno 2": "Daniel Maciel",
    "Turno 3": "Erick Cardenas Rodriguez",
}

ORDEM_GRUPOS = ["Turno 1", "Turno 2", "Turno 3"]

# Veículo de cada equipe (placa e altura do cesto), dos boletins dos supervisores (dez/2026).
# Se o relatório do GisWorks trouxer uma coluna de placa/veículo, ela tem prioridade (placa mais usada no dia).
VEICULOS = {
    "TURNO 2-2": "5A65 · 13 m",
    "TURNO 2-3": "5D29 · 13 m",
    "TURNO 3-2": "4719 · 16 m",
    "TURNO 3-4": "3D39 · 13 m",
    "TURNO 3-5": "3D19 · 13 m",
    "TURNO 3-6": "3J75 · 13 m",
}

# Equipes de apoio que entram no quadro (Alex, 18/12/2026: só a apoio 2 e a apoio 5). Busca pelo início do nome.
APOIO_NO_QUADRO = ["EQUIPE APOIO 2", "EQUIPE APOIO 5"]

# Horário de cada turno (Alex, 17/12/2026). Os turnos se sobrepõem, mas a OS vai para o turno pela equipe
# que fechou (prefixo TURNO x-y), não pela hora. O 3º turno vira a noite: o que ele fecha de madrugada
# (antes de VIRADA_3T h) conta no dia em que o turno começou (turno de 16/12 22h às 17/12 07h24 = dia 16).
HORARIOS = {"Turno 1": "06:00 às 15:24", "Turno 2": "14:00 às 23:24", "Turno 3": "22:00 às 07:24"}
VIRADA_3T = 12


def _grupo(turno):
    if turno.startswith("Turno "):
        return turno
    if "obra" in turno.lower():
        return "Obras"
    return "Apoio"


def _materiais(base, mat):
    """Materiais por (equipe, dia): [incluído, retirado, luminárias, relés] em unidades; só OS da base,
    atribuídas à equipe e ao dia do último fechamento."""
    vazio = {}
    if mat is None or mat.empty or "ID da Ordem/Inspeção" not in mat or "Ação" not in mat:
        return vazio
    m = mat.rename(columns={"ID da Ordem/Inspeção": "ID"})
    if "Tipo" in m:
        m = m[m["Tipo"].astype(str).eq("Ordem de Serviço")]
    dono = base.sort_values("fech").drop_duplicates("ID", keep="last")[["ID", "equipe", "dia_p"]]
    m = m.merge(dono, on="ID")
    if m.empty:
        return vazio
    m["qtd"] = pd.to_numeric(m.get("Quantidade"), errors="coerce").fillna(0)
    m["incl"] = m["Ação"].astype(str).str.startswith("Inclu")
    m["metro"] = m.get("Unidade de Medida", pd.Series("", index=m.index)).astype(str).eq("Metro")
    tp = m.get("Tipo do Produto", pd.Series("", index=m.index)).astype(str).str.upper().str.strip()
    prod = m.get("Produto", pd.Series("", index=m.index)).astype(str).str.upper()
    m["lum"] = tp.isin(["LAMPADA", "LUMINARIA"]) | prod.str.contains("PROJETOR")
    m["rele"] = tp.eq("RELE")
    m["dia"] = m["dia_p"]
    out = {}
    for (eq, dia), g in m.groupby(["equipe", "dia"]):
        un = g[~g["metro"]]
        out[(eq, int(dia))] = [
            int(round(un.loc[un["incl"], "qtd"].sum())),
            int(round(un.loc[~un["incl"], "qtd"].sum())),
            int(round(g.loc[g["incl"] & g["lum"], "qtd"].sum())),
            int(round(g.loc[g["incl"] & g["rele"], "qtd"].sum())),
        ]
    return out


def _dia_producao(d):
    """Dia de produção: a madrugada do 3º turno conta no dia em que o turno começou."""
    madrugada = d["turno"].eq("Turno 3") & (d["fech"].dt.hour < VIRADA_3T)
    dia = (d["fech"] - pd.to_timedelta(madrugada.astype(int), unit="D")).dt.day
    return dia.where(d["fech"].dt.day >= dia, 1)  # madrugada do dia 01 (turno começou no mês anterior)


def _zona(s):
    v = s.dropna().astype(str).str.strip()
    v = v[v.str.upper().str.startswith("ZONA")]
    return v.mode().iloc[0].title() if len(v) else ""


def _recebida_em(base):
    """Quando a equipe recebeu cada OS fechada: Data Lote; sem lote, o início da execução ou o fechamento.
    Lote lançado depois do fechamento (registro atrasado) não passa do fechamento."""
    rec = base["lote"] if "lote" in base else pd.Series(pd.NaT, index=base.index)
    if "iexec" in base:
        rec = rec.fillna(base["iexec"])
    rec = rec.fillna(base["fech"])
    return rec.where(rec <= base["fech"], base["fech"])


def _recebidas(base, abertas, ini_mes, fim):
    """OS que cada equipe recebeu (lote despachado) por dia: as já fechadas no mês (base) e as que ainda
    estão em aberto com equipe. Fechada sem lote conta no início da execução (ou no fechamento); lote lançado depois do fechamento conta no fechamento. Uma OS conta uma vez por equipe e dia, no dia do lote (mesma regra do 3º turno)."""
    partes = []
    if "lote" in base:
        # OS fechada sem lote (a equipe pegou direto, sem despacho em lote): conta como recebida
        # no início da execução ou, sem ele, no fechamento
        lote = _recebida_em(base)
        partes.append(pd.DataFrame({"ID": base["ID"].astype(str).str.strip(), "equipe": base["equipe"], "lote": lote}))
    if abertas is not None and not abertas.empty and "Equipe" in abertas and "Data Lote" in abertas:
        ab = abertas
        if "Tipo" in ab:
            ab = ab[ab["Tipo"].astype(str).str.contains("Ordem", case=False)]
        if "Origem" in ab:
            ab = ab[~ab["Origem"].astype(str).str.strip().eq("Obra")]
        if "Reclamante" in ab:
            ab = ab[~ab["Reclamante"].astype(str).str.strip().str.upper().eq("OBRA")]
        col_id = "ID" if "ID" in ab else "Número da OS" if "Número da OS" in ab else None
        if col_id:
            eq = ab["Equipe"].astype(str).str.strip()
            partes.append(pd.DataFrame({"ID": ab[col_id].astype(str).str.strip(), "equipe": eq,
                                        "lote": pd.to_datetime(ab["Data Lote"], dayfirst=True, errors="coerce")}))
    if not partes:
        return {}
    r = pd.concat(partes, ignore_index=True)
    r = r[r["lote"].notna() & (r["lote"] >= ini_mes) & (r["lote"] <= fim)
          & ~r["equipe"].isin(["", "nan", "None"])].copy()
    r["fech"] = r["lote"]
    r["turno"] = r["equipe"].str.upper().map(lambda e: "Turno 3" if e.startswith("TURNO 3") else "")
    r["dia_p"] = _dia_producao(r)
    # uma vez por OS, equipe e dia: OS redespachada à mesma equipe em outro dia conta de novo
    r = r.drop_duplicates(["ID", "equipe", "dia_p"])
    return r.groupby(["equipe", "dia_p"]).size().to_dict()


def montar(base, mat, ultimo, br, pc, insp=None, abertas=None):
    """base = OS do IPA (colunas equipe, turno, prazo, exec, esp, fech); insp = inspeções fechadas no mês
    (colunas equipe, turno, fech), que entram só no boletim de produção. Devolve (markdown, dados do site)."""
    n_dias = ultimo.day
    base = base.copy()
    base["dia_p"] = _dia_producao(base)
    mot = base.get("Motivos não realização", pd.Series("", index=base.index)).fillna("").astype(str).str.lower()
    nexe = ~base["exec"]
    base["obra_t"] = nexe & mot.str.contains("transformar em obra")
    base["conc"] = nexe & mot.str.contains("concession|fornecimento de energia")
    base["normal"] = nexe & mot.str.contains("encontrado normal")
    if insp is None or insp.empty:
        insp = pd.DataFrame(columns=["equipe", "dia_p"])
    else:
        insp = insp.copy()
        insp["dia_p"] = _dia_producao(insp)
    ins_n = insp.groupby(["equipe", "dia_p"]).size().to_dict()
    # OS fechadas no dia que a equipe tinha recebido em dia anterior (para a conta recebidas x fechadas fechar)
    rec_t = _recebida_em(base)
    ini = pd.Timestamp(ultimo.year, ultimo.month, 1)
    dia_rec = _dia_producao(pd.DataFrame({"fech": rec_t, "turno": base["turno"]}))
    base["antes"] = (rec_t < ini) | (dia_rec < base["dia_p"])
    try:
        rec_n = _recebidas(base, abertas, pd.Timestamp(ultimo.year, ultimo.month, 1), base["fech"].max())
    except Exception as e:  # nunca derruba o quadro
        print(f"Aviso: OS recebidas por equipe não calculadas ({type(e).__name__}: {e})")
        rec_n = {}
    tem_area = "Área" in base
    col_placa = next((c for c in base.columns
                      if any(k in str(c).lower() for k in ("placa", "veículo", "veiculo"))
                      and "motivo" not in str(c).lower()), None)
    mats = _materiais(base, mat)
    equipes = []
    for eq, g in base.groupby("equipe"):
        turno = g["turno"].iloc[0]
        if str(eq).upper().startswith(tuple(APOIO_NO_QUADRO)):
            turno = "Apoio"
        por_dia = g.groupby("dia_p")
        # por dia: [0 OS, 1 fora, 2 executadas, 3 mat. incluído, 4 retirado, 5 luminárias, 6 relés,
        #           7 transf. em obra, 8 via especial, 9 inspeções, 10 concessionária, 11 encontrado normal,
        #           12 OS recebidas (lote despachado para a equipe no dia), 13 fechadas que vieram de dias anteriores]
        dias, zonas, placas = [], [], []
        for d in range(1, n_dias + 1):
            x = por_dia.get_group(d) if d in por_dia.groups else g.iloc[0:0]
            dias.append([len(x), int((~x["prazo"]).sum()), int(x["exec"].sum())] + mats.get((eq, d), [0, 0, 0, 0])
                        + [int(x["obra_t"].sum()), int(x["esp"].sum()), int(ins_n.get((eq, d), 0)),
                           int(x["conc"].sum()), int(x["normal"].sum()), int(rec_n.get((eq, d), 0)), int(x["antes"].sum())])
            zonas.append(_zona(x["Área"]) if tem_area else "")
            if col_placa:
                v = x[col_placa].dropna().astype(str).str.strip()
                v = v[v != ""]
                placas.append(v.mode().iloc[0] if len(v) else "")
        if _grupo(turno) in ORDEM_GRUPOS or turno == "Apoio":  # 3 turnos + apoio 2 e 5 (APOIO_NO_QUADRO)
            equipes.append({"nome": eq, "grupo": _grupo(turno), "dias": dias, "zonas": zonas,
                            "veiculo": VEICULOS.get(str(eq).strip().upper(), ""), "placas": placas if any(placas) else []})
    equipes.sort(key=lambda e: (_ordem(e["grupo"]), e["nome"]))
    grupos = [g for g in ORDEM_GRUPOS + ["Apoio", "Obras"] if any(e["grupo"] == g for e in equipes)]
    dados = {
        "dias": [f"{d:02d}" for d in range(1, n_dias + 1)],
        "grupos": [{"nome": g, "supervisor": SUPERVISORES.get(g, ""), "horario": HORARIOS.get(g, "")} for g in grupos],
        "equipes": equipes,
    }

    # versão em texto (doc e site sem JavaScript): resumo por turno
    S = ["## Produção por equipe",
         "OS fechadas no mês pelas equipes dos 3 turnos e pelas equipes de apoio 2 e 5, na mesma base do IPA "
         "(sem origem Obra). As inspeções não entram no IPA, mas entram no boletim de produção do dia. "
         "Materiais em unidades, só das OS da base, atribuídos à equipe do último fechamento. "
         "O 3º turno (22h às 07h24) conta a madrugada no dia em que o turno começou.",
         "<!-- PRODUCAO -->"]
    linhas = []
    def tot(es, i):
        return sum(x[i] for e in es for x in e["dias"])

    for g in grupos:
        es = [e for e in equipes if e["grupo"] == g]
        os_, fora = tot(es, 0), tot(es, 1)
        sup = SUPERVISORES.get(g, "")
        ativos = sum(1 for e in es for x in e["dias"] if x[0])
        linhas.append((g + (f" ({sup})" if sup else ""), br(len(es)), br(os_), pc(100 * (os_ - fora) / os_ if os_ else 0),
                       br(tot(es, 2)), br(os_ / ativos, 1) if ativos else "—", br(tot(es, 3)), br(tot(es, 4))))
    cab = ["Turno / grupo", "Equipes", "OS", "IPA", "Executadas", "OS por equipe-dia", "Materiais incluídos", "Retirados"]
    S.append("| " + " | ".join(cab) + " |\n| " + " | ".join("---" for _ in cab) + " |\n"
             + "\n".join("| " + " | ".join(str(c) for c in l) + " |" for l in linhas))
    return "\n\n".join(S), dados


def _ordem(g):
    return (ORDEM_GRUPOS + ["Apoio", "Obras"]).index(g) if g in ORDEM_GRUPOS + ["Apoio", "Obras"] else 99
