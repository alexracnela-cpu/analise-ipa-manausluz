"""Quadro "Reclamantes especiais": OS em aberto e fechadas no mês de reclamantes
acompanhados de perto (fiscalização da UGPM Energia e da AGEMAN).

O repositório é público: CPF e telefone NÃO ficam aqui. A pessoa é achada pelo nome
no campo "Reclamante". Para achar também pelo documento, crie o secret do GitHub
RECLAMANTES_ESPECIAIS com uma linha por pessoa:  CPF;Nome;Atuação
(com o secret, a lista abaixo é substituída pela do secret).
"""
import os
import re
import unicodedata

import pandas as pd

# nome mostrado, atuação, palavras que precisam aparecer no campo Reclamante
ESPECIAIS = [
    ("Igor Almeida", "UGPM Energia", ["IGOR", "ALMEIDA"]),
    ("Sidney", "UGPM Energia", ["SIDNEY", "UGPM"]),
    ("Igo Colares", "UGPM Energia", ["IGO", "COLARES"]),
    ("Everaldo Santarém Leal", "AGEMAN", ["EVERALDO", "SANTAREM"]),
    ("André Ricardo Marinho Morais", "AGEMAN", ["ANDRE", "RICARDO", "MORAIS"]),
    ("Alexander Batista", "AGEMAN", ["ALEXANDER", "BATISTA"]),
    ("Antonio Amaranto", "AGEMAN", ["ANTONIO", "AMARANTO"]),
]


def _n(t):
    t = unicodedata.normalize("NFKD", str(t)).encode("ascii", "ignore").decode().upper()
    return " ".join(re.sub(r"[^A-Z0-9 ]", " ", t).split())


def _digitos(v):
    s = str(v).strip()
    if s.endswith(".0"):
        s = s[:-2]
    d = re.sub(r"\D", "", s)
    return d.zfill(11) if 0 < len(d) <= 11 else d


def pessoas():
    """Lista de dicts {nome, atuacao, palavras, docs}."""
    sec = os.environ.get("RECLAMANTES_ESPECIAIS", "").strip()
    if sec:
        out = []
        for lin in sec.splitlines():
            p = [x.strip() for x in lin.split(";")]
            if len(p) >= 2 and p[1]:
                pal = [w for w in _n(p[1]).split() if len(w) > 2][:2]
                out.append({"nome": p[1], "atuacao": p[2] if len(p) > 2 else "", "palavras": pal,
                            "docs": {_digitos(p[0])} if _digitos(p[0]) else set()})
        if out:
            return out
    return [{"nome": n, "atuacao": a, "palavras": w, "docs": set()} for n, a, w in ESPECIAIS]


def _col(df, testes, evita=()):
    for c in df.columns:
        n = _n(c).lower()
        if any(e in n for e in evita):
            continue
        if any(re.search(t, n) for t in testes):
            return c
    return None


def _quem(df, P):
    """Series com o índice da pessoa (ou -1) para cada linha."""
    crec = "Reclamante" if "Reclamante" in df else _col(df, [r"^reclamante$", r"^solicitante$"])
    cdoc = _col(df, [r"documento.*reclamante", r"^cpf", r"documento.*solicitante"])
    rec = df[crec].map(_n) if crec else pd.Series("", index=df.index)
    doc = df[cdoc].map(_digitos) if cdoc else pd.Series("", index=df.index)
    q = pd.Series(-1, index=df.index)
    for i, p in enumerate(P):
        m = rec.map(lambda r, w=p["palavras"]: bool(w) and all(re.search(rf"\b{x}\b", r) for x in w))
        if p["docs"]:
            m |= doc.isin(p["docs"])
        q[(q < 0) & m] = i
    return q, crec, cdoc


def _txt(v):
    s = "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()
    return "" if s.upper() in ("NAN", "NONE", "NAT", "-") else s


def _id(v):
    try:
        return str(int(float(v)))
    except (TypeError, ValueError):
        return _txt(v)


def _iso(ts):
    return None if ts is None or pd.isna(ts) else ts.strftime("%Y-%m-%dT%H:%M:00-04:00")


def montar(abertas, df, agora, eh_especial, sem_obra_mask, br, pc):
    """Devolve (markdown da seção, dados para o site, linha do diagnóstico) ou (None, None, aviso)."""
    P = pessoas()
    agora_ts = pd.Timestamp(agora)
    ini_mes = pd.Timestamp(agora.year, agora.month, 1)
    abertas_os, fech = [], []
    diag = []

    if abertas is not None and not abertas.empty:
        ab = abertas
        if "Tipo" in ab:
            ab = ab[ab["Tipo"].astype(str).str.contains("Ordem", case=False)]
        q, crec, cdoc = _quem(ab, P)
        cid = "ID" if "ID" in ab else _col(ab, [r"numero da os", r"^os$", r"^id$"])
        clog = "Logradouro" if "Logradouro" in ab else _col(ab, [r"^logradouro$", r"^endereco$"])
        ctipo = _col(ab, [r"tipo\s*(de|do)?\s*logradouro"])
        cbai = _col(ab, [r"^bairro"])
        cserv = _col(ab, [r"motivo", r"defeito", r"ocorrencia", r"servico", r"problema", r"assunto"],
                     evita=("nao exec", "data"))
        cst = "Status" if "Status" in ab else _col(ab, [r"^status", r"^situacao"])
        ceq = "Equipe" if "Equipe" in ab else _col(ab, [r"^equipe"])
        diag.append(f"Reclamantes especiais (abertas): reclamante = {crec}, documento = {cdoc}, OS = {cid}, "
                    f"logradouro = {clog}, bairro = {cbai}, serviço = {cserv}, status = {cst}, equipe = {ceq}; "
                    f"colunas do relatório: {', '.join(map(str, ab.columns))}")
        for i, r in ab[q >= 0].iterrows():
            p = P[q[i]]
            esp = eh_especial(r.get("Prioridade", ""))
            venc = r["ab"] + pd.Timedelta(hours=24 if esp else 48) if pd.notna(r["ab"]) else None
            eq = _txt(r[ceq]) if ceq else ""
            st = _txt(r[cst]) if cst else ""
            if st.lower() == "aberta":
                eq = ""
            nome = _txt(r[clog]) if clog else ""
            tipo = _txt(r[ctipo]) if ctipo else ""
            if tipo and not _n(nome).startswith(_n(tipo)):
                nome = f"{tipo} {nome}".strip()
            bai = _txt(r[cbai]) if cbai else ""
            abertas_os.append({
                "os": _id(r[cid]) if cid else "", "quem": p["nome"], "atuacao": p["atuacao"],
                "local": ", ".join(x for x in (nome, bai) if x), "servico": _txt(r[cserv]) if cserv else "",
                "ab": _iso(r["ab"]), "venc": _iso(venc), "esp": bool(esp),
                "equipe": eq, "status": st})
        abertas_os.sort(key=lambda x: x["venc"] or "9")

    if df is not None and not df.empty:
        d = df[(df["fech"] >= ini_mes) & (df["fech"] <= agora_ts) & (df["Tipo"] == "Ordem de Serviço")]
        d = d[sem_obra_mask(d)]
        q, _, _ = _quem(d, P)
        for i, r in d[q >= 0].iterrows():
            fech.append((q[i], r.get("Fechada no Prazo") == "Sim"))

    por = []
    for i, p in enumerate(P):
        a = [x for x in abertas_os if x["quem"] == p["nome"]]
        f = [ok for k, ok in fech if k == i]
        por.append({"nome": p["nome"], "atuacao": p["atuacao"], "abertas": len(a),
                    "atrasadas": sum(1 for x in a if x["venc"] and pd.Timestamp(x["venc"]).tz_localize(None) < agora_ts),
                    "fechadas": len(f), "no_prazo": sum(f)})
    nf, npz = len(fech), sum(ok for _, ok in fech)
    atr = sum(x["atrasadas"] for x in por)
    sem = sum(1 for x in abertas_os if not x["equipe"])
    dados = {"atualizado": _iso(agora_ts), "abertas": abertas_os, "pessoas": por,
             "fechadas": nf, "no_prazo": npz, "tem_abertas": abertas is not None}

    S = ["## Reclamantes especiais (UGPM Energia e AGEMAN)"]
    if abertas is None:
        S.append("Sem o relatório de OS em aberto nesta atualização.")
    else:
        S.append(f"{br(len(abertas_os))} OS em aberto desses reclamantes: {br(atr)} "
                 f"{'atrasada' if atr == 1 else 'atrasadas'} e {br(sem)} sem equipe.")
    if nf:
        S.append(f"No mês, {br(nf)} OS deles foram fechadas, {br(npz)} no prazo ({pc(100 * npz / nf)}).")
    S.append("<!-- ESPECIAIS -->")
    return "\n\n".join(S), dados, "\n".join(diag)
