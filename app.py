import hashlib
import hmac
import html
import json
import os
import random
import re
import time
from datetime import datetime, timedelta, timezone

import pandas as pd
import plotly.express as px
import streamlit as st
import requests
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

try:
    from impressao import formatar_canhoto, imprimir_texto
except Exception:
    formatar_canhoto = imprimir_texto = None

st.set_page_config(page_title="Restaurante do Brasinha", page_icon="🔥", layout="wide")

LARANJA, OURO = "#FF4B1F", "#FFC107"
PRECOS_MARMITA = {"P": 16.0, "M": 20.0, "G": 22.0}
CATEGORIAS = {
    "mistura_fixa": "Misturas fixas",
    "mistura_dia": "Misturas do dia",
    "acompanhamento": "Acompanhamentos",
    "bebida": "Bebidas e sucos",
    "sobremesa": "Sobremesas",
}
STATUS = ["Pendente", "Preparando", "Pronto", "Saiu para Entrega", "Finalizado"]
COL_ITENS = ["id", "pedido_id", "cardapio_id", "nome_item", "categoria", "tamanho",
             "acompanhamentos", "quantidade", "preco_unitario", "subtotal"]
COL_PEDIDOS = ["id", "cliente_nome", "telefone", "modalidade", "endereco", "forma_pagamento",
               "observacoes", "total", "status", "impresso", "criado_em"]
FIXAS = ["Parmegiana de frango", "Filé de frango empanado"]
ROTATIVAS = [
    "Bife acebolado", "Bife de pernil", "Bife de fígado", "Panqueca de carne", "Panqueca de pizza",
    "Panqueca de queijo", "Carne de panela", "Carne moída com legumes", "Feijoada", "Vaca atolada",
    "Bisteca", "Virado à paulista", "Frango assado", "Almôndegas", "Rocambole de carne moída"
]
ACOMP = [
    ("Batata frita", True), ("Farofa", True), ("Macarrão alho e óleo", True), ("Couve", True),
    ("Macarronada à bolonhesa", False), ("Macarrão pizzaiolo", False), ("Macarrão primavera", False)
]
BEBIDAS = [
    ("Água sem gás", 3.0), ("Água com gás", 3.5), ("Água 1,5 Litro", 5.0), ("Coquinha", 4.0),
    ("Coca-Cola Lata", 6.0), ("Mantiqueira", 2.5), ("Suco Ativ Plus", 2.5), ("Suco Frupic", 4.0),
    ("Suco Del Valle", 7.0)
]

MAX_TENTATIVAS_LOGIN = 5
BLOQUEIO_SEGUNDOS = 300
SESSAO_EXPIRA_SEGUNDOS = 1800
MAX_CHARS_CHAT = 300
MAX_MSGS_CHAT = 40


def brl(v):
    return f"R$ {float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def segredo(chave, padrao=""):
    try:
        v = st.secrets.get(chave)
    except Exception:
        v = None
    return v or os.environ.get(chave, padrao)


def _hash(s):
    return hashlib.sha256(s.encode()).hexdigest()


SENHA_ADMIN_ATUAL = segredo("ADMIN_PASSWORD", "admin123")
SENHA_DONA_ATUAL = segredo("DONA_PASSWORD", "marmita123")
USANDO_SENHA_PADRAO = (SENHA_ADMIN_ATUAL == "admin123") or (SENHA_DONA_ATUAL == "marmita123")

USUARIOS = {
    "admin": {"hash": _hash(SENHA_ADMIN_ATUAL), "papel": "admin", "nome": "Administrador"},
    "brasinha": {"hash": _hash(SENHA_DONA_ATUAL), "papel": "dona", "nome": "Brasinha"},
}

st.markdown(f"""
<style>
@import url('https://googleapis.com');
html, body, .stApp, button, input, textarea {{ font-family: 'DM Sans', sans-serif; }}
h1, h2, h3, .marca, .kpi-valor {{ font-family: 'Bricolage Grotesque', sans-serif; letter-spacing: -0.02em; }}
.stApp {{ background: #121212; color: #EDEDED; }}
section[data-testid="stSidebar"] {{ background: #161616; border-right: 1px solid #2a2a2a; }}
[data-testid="stVerticalBlockBorderWrapper"] {{ background: #1E1E1E; border-radius: 16px; border-color: #2c2c2c; }}
.marca {{ font-size: 1.9rem; font-weight: 800; color: {LARANJA}; line-height: 1; }}
.marca small {{ display: block; font-size: .8rem; font-weight: 500; color: #9a9a9a; margin-top: .3rem; }}
.kpi {{ background: #1E1E1E; border: 1px solid #2c2c2c; border-left: 4px solid {LARANJA}; border-radius: 16px; padding: 1rem 1.2rem; }}
.kpi-rotulo {{ color: #9a9a9a; font-size: .85rem; }}
.kpi-valor {{ font-size: 2rem; font-weight: 800; color: {OURO}; }}
.badge {{ display: inline-block; padding: .15rem .7rem; border-radius: 999px; font-size: .78rem; font-weight: 700; }}
.b-Pendente {{ background: {OURO}22; color: {OURO}; }} .b-Preparando {{ background: {LARANJA}22; color: {LARANJA}; }}
.b-Saiu {{ background: #3b82f622; color: #7db1ff; }} .b-Finalizado {{ background: #22c55e22; color: #5fd68a; }}
.stButton > button, .stFormSubmitButton > button {{ background: {LARANJA}; color: #fff; border: 0; border-radius: 12px; font-weight: 700; }}
.stButton > button:hover, .stFormSubmitButton > button:hover {{ background: #ff6a45; color: #fff; }}
:focus-visible {{ outline: 2px solid {OURO} !important; outline-offset: 2px; }}
@media (max-width: 640px) {{ .kpi-valor {{ font-size: 1.5rem; }} }}
</style>
""", unsafe_allow_html=True)


@st.cache_resource
def get_supabase():
    url, key = segredo("SUPABASE_URL"), segredo("SUPABASE_KEY")
    if not url or not key or url.startswith("COLE") or key.startswith("COLE"):
        return None
    from supabase import create_client
    return create_client(url, key)


SB = get_supabase()


def _catalogo_padrao():
    itens = []

    def add(nome, cat, disp, unit=None):
        marm = cat.startswith("mistura")
        itens.append({
            "id": len(itens) + 1, "nome": nome, "categoria": cat, "disponivel_hoje": disp,
            "descricao": "Acompanha arroz e feijão." if marm else "",
            "preco_p": PRECOS_MARMITA["P"] if marm else None,
            "preco_m": PRECOS_MARMITA["M"] if marm else None,
            "preco_g": PRECOS_MARMITA["G"] if marm else None,
            "preco_unitario": unit
        })

    for n in FIXAS:
        add(n, "mistura_fixa", True)
    for n in ROTATIVAS:
        add(n, "mistura_dia", False)
    for n, d in ACOMP:
        add(n, "acompanhamento", d)
    for n, p in BEBIDAS:
        add(n, "bebida", True, p)
    return itens


def _demo():
    rnd, agora, cat = random.Random(7), datetime.now(timezone.utc), _catalogo_padrao()
    marm = [c for c in cat if c["categoria"].startswith("mistura")]
    beb = [c for c in cat if c["categoria"] == "bebida"]
    peds, itens = [], []
    for i in range(1, 181):
        quando = agora - (timedelta(hours=rnd.random() * 10) if i <= 8 else timedelta(days=rnd.random() * 89))
        total = 0.0
        for _ in range(rnd.choice([1, 1, 1, 2])):
            m, t = rnd.choice(marm), rnd.choices(["P", "M", "G"], [3, 4, 3])[0]
            itens.append({
                "id": len(itens) + 1, "pedido_id": i, "cardapio_id": m["id"], "nome_item": m["nome"],
                "categoria": m["categoria"], "tamanho": t, "acompanhamentos": "", "quantidade": 1,
                "preco_unitario": PRECOS_MARMITA[t], "subtotal": PRECOS_MARMITA[t]
            })
            total += PRECOS_MARMITA[t]
        if rnd.random() < 0.6:
            b = rnd.choice(beb)
            itens.append({
                "id": len(itens) + 1, "pedido_id": i, "cardapio_id": b["id"], "nome_item": b["nome"],
                "categoria": "bebida", "tamanho": None, "acompanhamentos": "", "quantidade": 1,
                "preco_unitario": b["preco_unitario"], "subtotal": b["preco_unitario"]
            })
            total += b["preco_unitario"]
        recente = i <= 8
        peds.append({
            "id": i, "cliente_nome": "Cliente WhatsApp", "telefone": "(11) 98888-7777",
            "modalidade": rnd.choice(["Entrega", "Retirada"]),
            "endereco": "Rua Exemplo, 123", "forma_pagamento": rnd.choice(["Pix", "Crédito", "Débito"]),
            "observacoes": "", "total": total, "impresso": True, "criado_em": quando,
            "status": rnd.choice(STATUS[:3]) if recente else "Finalizado"
        })
    return peds, itens


def _local():
    if "db_cardapio" not in st.session_state:
        st.session_state.db_cardapio = _catalogo_padrao()
        st.session_state.db_pedidos, st.session_state.db_itens = _demo()
    return st.session_state


def _dt(serie):
    return pd.to_datetime(serie, utc=True).dt.tz_convert("America/Sao_Paulo").dt.tz_localize(None)


def carregar_cardapio():
    dados = SB.table("cardapio").select("*").order("id").execute().data if SB else _local().db_cardapio
    df = pd.DataFrame(dados)
    for c in ["preco_p", "preco_m", "preco_g", "preco_unitario"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def atualizar_item(item_id, campos):
    if SB:
        SB.table("cardapio").update(campos).eq("id", item_id).execute()
    else:
        for it in _local().db_cardapio:
            if it["id"] == item_id:
                it.update(campos)


def inserir_item(campos):
    if SB:
        SB.table("cardapio").insert(campos).execute()
    else:
        db = _local().db_cardapio
        db.append({
            "id": max(i["id"] for i in db) + 1, "preco_p": None, "preco_m": None,
            "preco_g": None, "preco_unitario": None, **campos
        })


def carregar_pedidos():
    dados = SB.table("pedidos").select("*").order("id", desc=True).limit(1000).execute().data if SB else _local().db_pedidos
    df = pd.DataFrame(dados, columns=None if dados else COL_PEDIDOS)
    if not df.empty:
        df["criado_em"] = _dt(df["criado_em"])
        df["total"] = pd.to_numeric(df["total"])
        df = df.sort_values("id", ascending=False)
    return df


def carregar_itens():
    dados = SB.table("itens_pedido").select("*").limit(5000).execute().data if SB else _local().db_itens
    df = pd.DataFrame(dados, columns=None if dados else COL_ITENS)
    if not df.empty:
        for c in ["quantidade", "subtotal", "preco_unitario"]:
            df[c] = pd.to_numeric(df[c])
    return df


def atualizar_status(pid, chave):
    novo = st.session_state[chave]
    if SB:
        SB.table("pedidos").update({"status": novo}).eq("id", pid).execute()
    else:
        for p in _local().db_pedidos:
            if p["id"] == pid:
                p["status"] = novo
    st.toast(f"Pedido #{pid}: {novo}", icon="✅")


def registrar_pedido(pedido, itens):
    if SB:
        pid = SB.table("pedidos").insert(pedido).execute().data[0]["id"]
    db = _local()
    pid = max([p["id"] for p in db.db_pedidos] + (0)) + 1
    db.db_pedidos.append({**pedido, "id": pid, "impresso": False, "criado_em": datetime.now(timezone.utc)})
    for i in itens:
        db.db_itens.append({**i, "id": len(db.db_itens) + 1, "pedido_id": pid})
    return pid


def verificar_sessao():
    user = st.session_state.get("user")
    if not user:
        return None
    ultimo_acesso = st.session_state.get("ultimo_acesso", 0)
    if time.time() - ultimo_acesso > SESSAO_EXPIRA_SEGUNDOS:
        st.session_state.pop("user", None)
        st.warning("Sua sessão expirou após 30 minutos de inatividade. Entre novamente.")
        return None
    st.session_state["ultimo_acesso"] = time.time()
    return user


def tela_login():
    st.session_state.setdefault("login_falhas", 0)
    st.session_state.setdefault("login_bloqueado_ate", 0)

    _, meio, _ = st.columns([1, 1.2, 1])
    with meio:
        st.markdown('<div class="marca" style="margin-top:4rem">Brasinha<small>Marmitas caseiras. Painel de gestão.</small></div>', unsafe_allow_html=True)
        with st.container(border=True):
            agora = time.time()
            bloqueado_ate = st.session_state["login_bloqueado_ate"]
            if agora < bloqueado_ate:
                restante = int(bloqueado_ate - agora)
                st.error(f"Muitas tentativas incorretas. Tente novamente em {restante} segundos.")
                return

            with st.form("login"):
                u = st.text_input("Usuário").strip().lower()
                s = st.text_input("Senha", type="password")
                if st.form_submit_button("Entrar", use_container_width=True):
                    reg = USUARIOS.get(u)
                    if reg and hmac.compare_digest(reg["hash"], _hash(s)):
                        st.session_state["login_falhas"] = 0
                        st.session_state["login_bloqueado_ate"] = 0
                        st.session_state["ultimo_acesso"] = time.time()
                        st.session_state["user"] = {"login": u, **reg}
                        st.rerun()
                    else:
                        st.session_state["login_falhas"] += 1
                        if st.session_state["login_falhas"] >= MAX_TENTATIVAS_LOGIN:
                            st.session_state["login_bloqueado_ate"] = time.time() + BLOQUEIO_SEGUNDOS
                            st.session_state["login_falhas"] = 0
                            st.rerun()
                        restantes = MAX_TENTATIVAS_LOGIN - st.session_state["login_falhas"]
                        st.error(f"Usuário ou senha incorretos. ({restantes} tentativa(s) restante(s))")


def _kpis_cardapio(df):
    cols = st.columns(4)
    for col, (k, nome) in zip(cols, CATEGORIAS.items()):
        ativos = int(df[(df.categoria == k) & df.disponivel_hoje].shape[0])
        total_cat = int((df.categoria == k).sum())
        col.markdown(
            f'<div class="kpi"><div class="kpi-rotulo">{nome}</div><div class="kpi-valor">{ativos}</div>'
            f'<div class="kpi-rotulo">ativos hoje de {total_cat}</div></div>',
            unsafe_allow_html=True
        )
    st.write("")


def _toggle_item(item_id, nome_item, chave_toggle):
    novo_estado = st.session_state[chave_toggle]
    atualizar_item(item_id, {"disponivel_hoje": novo_estado})
    status_txt = "ativado" if novo_estado else "desativado"
    st.toast(f"{nome_item}: {status_txt}!", icon="🔥" if novo_estado else "⏸️")


def pagina_hoje():
    st.title("O que tem hoje")
    st.caption("Toque nos botões abaixo para ativar ou desativar os itens disponíveis hoje no WhatsApp.")
    df = carregar_cardapio()
    _kpis_cardapio(df)

    if st.button("🔄 Começar um novo dia (desativar misturas do dia e acompanhamentos)"):
        for r in df[df.categoria.isin(["mistura_dia", "acompanhamento"]) & df.disponivel_hoje].itertuples():
            atualizar_item(int(r.id), {"disponivel_hoje": False})
        st.toast("Novo dia iniciado! Marque o que tem na cozinha hoje.", icon="🔥")
        st.rerun()

    st.divider()
    for cat_key, cat_nome in CATEGORIAS.items():
        st.subheader(cat_nome)
        sub = df[df.categoria == cat_key]
        cols = st.columns(3)
        for idx, r in enumerate(sub.itertuples()):
            with cols[idx % 3]:
                with st.container(border=True):
                    chave = f"tgl_{r.id}"
                    st.toggle(
                        r.nome,
                        value=bool(r.disponivel_hoje),
                        key=chave,
                        on_change=_toggle_item,
                        args=(int(r.id), r.nome, chave)
                    )


def salvar_diff(orig, novo, cols):
    n = 0
    for idx in novo.index:
        mud = {}
        for c in cols:
            a, b = orig.at[idx, c], novo.at[idx, c]
            if pd.isna(a) and pd.isna(b):
                continue
            if not (pd.isna(a) or pd.isna(b)) and a == b:
                continue
            if pd.isna(b):
                mud[c] = None
            elif c == "disponivel_hoje":
                mud[c] = bool(b)
            elif c.startswith("preco"):
                mud[c] = float(b)
            else:
                mud[c] = str(b)
        if mud:
            atualizar_item(int(idx), mud)
            n += 1
    return n


def pagina_editar_cardapio(filtro):
    admin = st.session_state.user["papel"] == "admin"
    st.title("Editar cardápio")
    st.session_state.setdefault("ver_ed", 0)
    df = carregar_cardapio()
    _kpis_cardapio(df)

    # 1. SELEÇÃO RÁPIDA COM BOTÕES (1 TOQUE - SEM LIMITE DE QUANTIDADE)
    st.subheader("⚡ Ativação rápida do dia (toque para marcar/desmarcar)")
    st.caption("Selecione quantas misturas, acompanhamentos, sobremesas e bebidas desejar.")

    grupos_rapidos = [
        ("🍖 Misturas (Fixas e do Dia)", df[~df["categoria"].isin(["acompanhamento", "sobremesa", "bebida"])]),
        ("🥗 Acompanhamentos", df[df["categoria"] == "acompanhamento"]),
        ("🍨 Sobremesas (Mousse, Açaí, etc.)", df[df["categoria"] == "sobremesa"]),
        ("🥤 Bebidas e Sucos", df[df["categoria"] == "bebida"]),
    ]

    selecoes = {}
    for titulo_grupo, sub_df in grupos_rapidos:
        if sub_df.empty:
            continue
        opcoes = sub_df["nome"].tolist()
        ativos = sub_df[sub_df["disponivel_hoje"] == True]["nome"].tolist()
        selecoes[titulo_grupo] = (
            sub_df,
            st.pills(
                titulo_grupo,
                opcoes,
                default=ativos,
                selection_mode="multi",
                key=f"pills_{titulo_grupo}_{st.session_state.ver_ed}",
            ),
        )

    if st.button("💾 Salvar disponibilidade do dia", type="primary"):
        alterados = 0
        for _, (sub_df, marcados) in selecoes.items():
            marcados_set = set(marcados or [])
            for _, row in sub_df.iterrows():
                novo_status = row["nome"] in marcados_set
                if bool(row["disponivel_hoje"]) != novo_status:
                    atualizar_item(int(row["id"]), {"disponivel_hoje": novo_status})
                    alterados += 1
        st.session_state.ver_ed += 1
        st.toast(f"{alterados} item(ns) atualizado(s)!" if alterados else "Nenhuma alteração.", icon="✅")
        st.rerun()

    st.divider()

    # 2. TABELA COMPLETA PARA EDITAR NOMES, DESCRIÇÕES E PREÇOS
    with st.expander("✏️ Editar nomes, descrições e preços (P/M/G ou Unitário)", expanded=False):
        if not admin:
            st.info("Modo operação: você pode alterar descrições e disponibilidade. Os preços são alterados apenas pelo administrador.")

        cats = list(CATEGORIAS) if filtro == "Todas" else [k for k, v in CATEGORIAS.items() if v == filtro]
        for cat in cats:
            st.subheader(CATEGORIAS[cat])
            precos = ["preco_unitario"] if cat in ("bebida", "sobremesa") else ([] if cat == "acompanhamento" else ["preco_p", "preco_m", "preco_g"])
            cols_ed = ["nome", "descricao", "disponivel_hoje"] + precos
            sub = df[df["categoria"] == cat].set_index("id")
            if sub.empty:
                st.caption("Nenhum item cadastrado nesta categoria.")
                continue
            fmt = lambda t: st.column_config.NumberColumn(t, format="R$ %.2f", min_value=0.0, step=0.5)
            cfg = {
                "nome": "Nome",
                "descricao": "Descrição",
                "disponivel_hoje": st.column_config.CheckboxColumn("Disponível hoje"),
                "preco_p": fmt("P"),
                "preco_m": fmt("M"),
                "preco_g": fmt("G"),
                "preco_unitario": fmt("Preço"),
            }
            bloqueadas = [] if admin else ["nome"] + precos
            novo = st.data_editor(
                sub[cols_ed], column_config=cfg, disabled=bloqueadas, hide_index=True,
                use_container_width=True, key=f"ed_{cat}_{st.session_state.ver_ed}"
            )
            if st.button(f"Salvar alterações ({CATEGORIAS[cat]})", key=f"sv_{cat}"):
                try:
                    n = salvar_diff(sub, novo, cols_ed)
                    st.session_state.ver_ed += 1
                    st.toast(f"{n} item(ns) atualizado(s)." if n else "Nada para salvar.", icon="✅" if n else "ℹ️")
                    st.rerun()
                except Exception as e:
                    if "cardapio_nome_key" in str(e) or "23505" in str(e):
                        st.error("⚠️ Já existe um item com esse mesmo nome cadastrado no banco!")
                    else:
                        st.error(f"Erro ao salvar: {e}")

def notificar_whatsapp_cliente(telefone, pedido_id, novo_status):
    token = st.secrets.get("WHATSAPP_TOKEN", "")
    phone_id = st.secrets.get("WHATSAPP_PHONE_ID", "")
    if not token or not phone_id or not telefone:
        return

    numero = "".join(filter(str.isdigit, str(telefone)))
    if len(numero) in (10, 11):
        numero = "55" + numero

    mensagens = {
        "Preparando": f"🔥 *Restaurante do Brasinha:* Seu pedido *#{pedido_id}* já está sendo preparado na cozinha!",
        "Pronto": f"✅ *Restaurante do Brasinha:* Seu pedido *#{pedido_id}* está pronto! Se escolheu retirada, já pode vir buscar no balcão.",
        "Saiu para Entrega": f"🛵💨 *Restaurante do Brasinha:* Seu pedido *#{pedido_id}* acabou de sair para entrega! Fique atento ao portão/campainha."
    }
    texto = mensagens.get(novo_status)
    if not texto:
        return

    url = f"https://facebook.com{phone_id}/messages"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    payload = {
        "messaging_product": "whatsapp",
        "to": numero,
        "type": "text",
        "text": {"body": texto}
    }
    try:
        requests.post(url, json=payload, headers=headers, timeout=10)
    except Exception:
        pass


def atualizar_status(pedido_id, chave_widget):
    novo = st.session_state[chave_widget]
    SB.table("pedidos").update({"status": novo, "status_pedido": novo}).eq("id", pedido_id).execute()
    res = SB.table("pedidos").select("cliente_whatsapp").eq("id", pedido_id).execute()
    if res.data and res.data[0].get("cliente_whatsapp"):
        notificar_whatsapp_cliente(res.data[0]["cliente_whatsapp"], pedido_id, novo)

def pagina_pedidos():
    st.title("Monitor de pedidos")
    filtro = st.radio("Mostrar", ["Em aberto", "Todos"] + STATUS, horizontal=True)
    st.session_state.setdefault("ultimo_id_visto", None)

    @st.fragment(run_every=10)
    def lista():
        ped, itens = carregar_pedidos(), carregar_itens()
        if not ped.empty:
            maior_id = int(ped["id"].max())
            if st.session_state["ultimo_id_visto"] is not None and maior_id > st.session_state["ultimo_id_visto"]:
                st.toast(f"🔔 Novo pedido recebido! (#{maior_id})", icon="🔥")
            st.session_state["ultimo_id_visto"] = maior_id

        if filtro == "Em aberto":
            ped = ped[ped.status != "Finalizado"]
        elif filtro != "Todos":
            ped = ped[ped.status == filtro]

        if ped.empty:
            st.info("Nenhum pedido nesta visão. A lista atualiza sozinha a cada 10 segundos.")
            return

        for p in ped.head(40).to_dict("records"):
            its = itens[itens.pedido_id == p["id"]].to_dict("records")
            with st.container(border=True):
                a, b = st.columns([3, 2])
                cls = "Saiu" if p["status"].startswith("Saiu") else p["status"]
                status_safe = html.escape(str(p["status"]))
                a.markdown(
                    f"**Pedido #{int(p['id'])}** &nbsp; {p['criado_em']:%d/%m %H:%M} &nbsp; "
                    f'<span class="badge b-{cls}">{status_safe}</span>',
                    unsafe_allow_html=True
                )
            for i in its:
                tam = f" ({i['tamanho']})" if i.get("tamanho") else ""
                ac = f" com {i['acompanhamentos']}" if i.get("acompanhamentos") else ""
                a.write(f"**{int(i['quantidade'])}x** {i['nome_item']}{tam}{ac}")
            if not its and p.get("resumo_pedido"):
                a.write(p["resumo_pedido"])
            else:
                obs_txt = f" | Obs: {p['observacoes']}" if p.get("observacoes") else ""
                a.caption(f"{p.get('modalidade')}: {p.get('endereco') or 'retirada no balcão'} | {p.get('forma_pagamento')}{obs_txt}")
            valor_exibir = p.get("valor_total") if pd.notna(p.get("valor_total")) else (p.get("valor") if pd.notna(p.get("valor")) else 0.0)
            b.markdown(f"<div class='kpi-valor'>{brl(valor_exibir)}</div>", unsafe_allow_html=True)
            chave = f"st_{int(p['id'])}"
            status_atual = p.get("status_pedido") or p.get("status") or "Pendente"
            b.selectbox(
                "Status", STATUS, index=STATUS.index(status_atual) if status_atual in STATUS else 0, key=chave,
                on_change=atualizar_status, args=(int(p["id"]), chave)
            )

            if b.button("🖨️ Imprimir canhoto", key=f"imp_{int(p['id'])}"):
                    try:
                        if imprimir_texto is None:
                            raise RuntimeError("módulo impressao.py indisponível")
                        imprimir_texto(formatar_canhoto(p, its))
                        st.toast("Canhoto enviado à impressora.", icon="🖨️")
                    except Exception as e:
                        st.toast(f"Não foi possível imprimir: {e}", icon="⚠️")
    lista()
def pagina_relatorios():
    st.title("Relatórios e Fechamento de Caixa")
    periodo = st.radio("Período", ["Diária (hoje)", "Mensal (últimos 30 dias)", "Trimestral (últimos 90 dias)"], horizontal=True)
    agora = pd.Timestamp.now(tz="America/Sao_Paulo").tz_localize(None)
    inicio = {"D": agora.normalize(), "M": agora - pd.Timedelta(days=30), "T": agora - pd.Timedelta(days=90)}[periodo[0]]
    ped, itens = carregar_pedidos(), carregar_itens()
    ped = ped[ped.criado_em >= inicio] if not ped.empty else ped

    # Desconsidera pedidos cancelados ou de teste no fechamento financeiro
    col_status = next((c for c in ["status_pedido", "status"] if c in ped.columns), None)
    if not ped.empty and col_status:
        ped = ped[~ped[col_status].astype(str).str.lower().isin(["cancelado", "teste"])]

    # Identifica a coluna de forma de pagamento (forma_pagamento ou pagamento)
    col_pag = next((c for c in ["forma_pagamento", "pagamento"] if c in ped.columns), None)
    if not ped.empty and col_pag:
        ped[col_pag] = ped[col_pag].fillna("Não informado").astype(str).str.strip()
        opcoes_pag = ["Todas"] + sorted(ped[col_pag].unique().tolist())
        filtro_pag = st.pills("💳 Filtrar por Forma de Pagamento:", opcoes_pag, default="Todas", selection_mode="single")
        if filtro_pag and filtro_pag != "Todas":
            ped = ped[ped[col_pag] == filtro_pag]

    itens = itens[itens.pedido_id.isin(ped.id)] if not itens.empty else itens
    vals = pd.to_numeric(ped["valor_total"], errors="coerce").fillna(0.0) if "valor_total" in ped.columns else pd.Series([0.0]*len(ped))
    fat, n = float(vals.sum()) if len(ped) else 0.0, len(ped)

    for col, (rot, val) in zip(st.columns(3), [
        ("Faturamento líquido", brl(fat)),
        ("Pedidos válidos", str(n)),
        ("Ticket médio", brl(fat / n if n else 0))
    ]):
        col.markdown(f'<div class="kpi"><div class="kpi-rotulo">{rot}</div><div class="kpi-valor">{val}</div></div>', unsafe_allow_html=True)

    st.write("")
    if not n:
        st.info("Ainda não há pedidos válidos para este filtro/período.")
        return

    # FECHAMENTO POR FORMA DE PAGAMENTO (CONFERÊNCIA DE CAIXA)
    if col_pag:
        st.subheader("💰 Conferência por Forma de Pagamento")
        ped_calc = ped.copy()
        ped_calc["_valor"] = pd.to_numeric(ped_calc["valor_total"], errors="coerce").fillna(0.0)
        resumo_pag = (
            ped_calc.groupby(col_pag, as_index=False)
            .agg(Quantidade=("id", "count"), Total_Num=("_valor", "sum"))
            .sort_values("Total_Num", ascending=False)
        )
        cols_cards = st.columns(min(len(resumo_pag), 4))
        for idx, row in resumo_pag.iterrows():
            c_alvo = cols_cards[idx % len(cols_cards)]
            c_alvo.markdown(
                f'<div class="kpi"><div class="kpi-rotulo">{row[col_pag]} ({int(row["Quantidade"])} ped.)</div>'
                f'<div class="kpi-valor">{brl(row["Total_Num"])}</div></div>',
                unsafe_allow_html=True
            )
        st.write("")
        resumo_exibir = resumo_pag[[col_pag, "Quantidade"]].copy()
        resumo_exibir["Valor Total"] = resumo_pag["Total_Num"].map(brl)
        resumo_exibir = resumo_exibir.rename(columns={col_pag: "Forma de Pagamento"})
        st.dataframe(resumo_exibir, hide_index=True, use_container_width=True)
        st.divider()
        # LISTA DETALHADA DOS PEDIDOS INCLUSOS NO FILTRO PARA BATER COM OS CUPONS IMPRESSOS
        titulo_lista = f"🧾 Pedidos inclusos ({filtro_pag})" if (col_pag and filtro_pag != "Todas") else "🧾 Todos os pedidos inclusos no período"
        st.subheader(titulo_lista)

        ped_det = ped.copy().sort_values("criado_em", ascending=False)
        ped_det["Pedido"] = "#" + ped_det["id"].astype(str)
        ped_det["Horário"] = pd.to_datetime(ped_det["criado_em"]).dt.strftime("%d/%m %H:%M")
        ped_det["Valor"] = pd.to_numeric(ped_det["valor_total"], errors="coerce").fillna(0.0).map(brl)

        cols_mostrar = ["Pedido", "Horário"]
        if col_pag:
            cols_mostrar.append(col_pag)
        if "resumo_pedido" in ped_det.columns:
            ped_det["Resumo"] = ped_det["resumo_pedido"].fillna("").astype(str).str.replace("\n", " | ")
            cols_mostrar.append("Resumo")
        if col_status:
            cols_mostrar.append(col_status)
        cols_mostrar.append("Valor")

        renomear = {col_pag: "Pagamento", col_status: "Status"} if col_pag and col_status else {}
        st.dataframe(
            ped_det[cols_mostrar].rename(columns=renomear),
            hide_index=True,
            use_container_width=True,
        )
        st.divider()

    def barras(df, x, y, titulo, horizontal=True, cor=LARANJA):
        fig = px.bar(
            df, x=y if horizontal else x, y=x if horizontal else y, orientation="h" if horizontal else "v",
            title=titulo, template="plotly_dark", color_discrete_sequence=[cor], text_auto=True
        )
        fig.update_layout(
            paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", margin=dict(l=0, r=0, t=50, b=0),
            yaxis=dict(autorange="reversed") if horizontal else {}, xaxis_title=None, yaxis_title=None
        )
        st.plotly_chart(fig, use_container_width=True)

    itens_ok = itens.copy()
    if not itens_ok.empty and "quantidade" in itens_ok.columns:
        itens_ok["quantidade"] = pd.to_numeric(itens_ok["quantidade"], errors="coerce").fillna(0)
        c1, c2 = st.columns(2)
        with c1:
            top = itens_ok[itens_ok["categoria"].isin(["mistura_fixa", "mistura_dia"])].groupby("nome_item")["quantidade"].sum().nlargest(10).reset_index()
            barras(top, "nome_item", "quantidade", "Misturas mais vendidas")
        with c2:
            tam = itens_ok[itens_ok["tamanho"].notna()].groupby("tamanho")["quantidade"].sum().reindex(["P", "M", "G"], fill_value=0).reset_index()
            barras(tam, "tamanho", "quantidade", "Preferência por tamanho", horizontal=False, cor=OURO)
            beb = itens_ok[itens_ok["categoria"] == "bebida"].groupby("nome_item")["quantidade"].sum().nlargest(10).reset_index()
            if not beb.empty:
                barras(beb, "nome_item", "quantidade", "Bebidas e sucos mais vendidos", cor=OURO)
    else:
        st.info("Os gráficos detalhados por mistura e tamanho aparecerão conforme os itens forem registrados.")

def montar_prompt(card):
    d = card[card.disponivel_hoje]

    def lista_marmitas(cat):
        r = d[d.categoria == cat]
        if r.empty:
            return "(nenhum hoje)"
        itens_fmt = []
        for x in r.itertuples():
            pp = PRECOS_MARMITA["P"] if pd.isna(x.preco_p) else x.preco_p
            pm = PRECOS_MARMITA["M"] if pd.isna(x.preco_m) else x.preco_m
            pg = PRECOS_MARMITA["G"] if pd.isna(x.preco_g) else x.preco_g
            itens_fmt.append(f"{x.nome} [P: {brl(pp)} | M: {brl(pm)} | G: {brl(pg)}]")
        return "; ".join(itens_fmt)

    def lista_simples(cat, preco=False):
        r = d[d.categoria == cat]
        if r.empty:
            return "(nenhum hoje)"
        return "; ".join(f"{x.nome} ({brl(x.preco_unitario)})" if preco else x.nome for x in r.itertuples())

    return f"""Você é o atendente virtual oficial do RESTAURANTE DO BRASINHA (marmitas caseiras e bebidas) no WhatsApp.
AÇÃO PRIORITÁRIA - ENVIO DO CARDÁPIO ONLINE:
- Logo na primeira resposta de boas-vindas OU sempre que o cliente mencionar a palavra "cardápio", "menu", "opções" ou perguntar o que tem hoje, sua PRIMEIRA ação obrigatória é enviar o link do nosso Cardápio Online Interativo:
👉 https://cardapio-brasinha-gerzohbp3sge8artizz4tc.streamlit.app
- Explique em 1 frase curta que ele pode clicar no link acima para montar a marmita visualmente pelo celular (escolhendo mistura, acompanhamentos, tamanho e bebidas), OU, se preferir, pode fazer o pedido digitando aqui mesmo no chat.
ESTILO: mensagens curtas (2 a 3 linhas), UMA pergunta por vez, tom cordial e acolhedor.
CATÁLOGO ESTRITO (nunca invente itens, sabores, preços ou promoções; se pedirem algo fora da lista, diga que acabou e ofereça uma opção da lista):
- Misturas que têm TODOS OS DIAS (acompanham arroz e feijão): {lista_marmitas('mistura_fixa')}
- Misturas do dia (acompanham arroz e feijão): {lista_marmitas('mistura_dia')}
- Acompanhamentos disponíveis hoje (sem custo extra): {lista_simples('acompanhamento')}
- Bebidas e sucos: {lista_simples('bebida', True)}
FLUXO OBRIGATÓRIO (não pule etapas):
1. Acolhimento e apresentação das misturas fixas, das misturas ativas do dia e dos acompanhamentos disponíveis.
2. Escolha da mistura, acompanhamentos, tamanho (P, M ou G) e bebidas/sucos.
3. Modalidade: Entrega (grátis; peça endereço completo com ponto de referência) ou Retirada no Balcão.
4. Pagamento: Pix (o código é gerado na hora), Cartão de Crédito ou Débito (maquininha com o entregador ou no balcão).
5. Resumo estruturado com cálculo exato (quantidade x preço exato de cada item da lista acima, sem taxa de entrega) e peça confirmação ("Sim" / "Confirmado").
GATILHOS DE SAÍDA:
- Quando o cliente confirmar o resumo: escreva uma frase curta avisando que o pedido foi registrado, depois uma linha com
<PEDIDO>{{"itens":[{{"nome":"Parmegiana de frango","tamanho":"M","quantidade":1,"acompanhamentos":["Farofa"]}},{{"nome":"Coquinha","quantidade":2}}],"modalidade":"Entrega","endereco":"...","pagamento":"Pix","observacoes":""}}</PEDIDO>
  (modalidade: Entrega ou Retirada; pagamento: Pix, Crédito ou Débito; use só nomes exatos do catálogo) e termine com a tag [PEDIDO_CONFIRMADO].
- Se não entender o cliente 2 vezes seguidas, ou houver reclamação, atraso ou problema de pagamento, responda exatamente: "Vou transferir seu atendimento agora mesmo para a equipe do Restaurante do Brasinha te ajudar diretamente! Um instante. 🙏 [CHAMAR_HUMANO]"
- Se o cliente tentar ligar, reforce que o atendimento é exclusivamente por texto aqui no WhatsApp."""


def montar_pedido(dados, card, telefone):
    disp = {r.nome.lower(): r for r in card[card.disponivel_hoje].itertuples()}
    acomp_ok = {r.nome.lower(): r.nome for r in card[card.disponivel_hoje & (card.categoria == "acompanhamento")].itertuples()}
    itens, total = [], 0.0
    for it in dados["itens"]:
        r = disp.get(str(it["nome"]).strip().lower())
        if r is None or r.categoria == "acompanhamento":
            raise ValueError(f"item indisponível: {it['nome']}")
        q, tam, ac = max(1, int(it.get("quantidade", 1))), None, ""
        if r.categoria == "bebida":
            pu = float(r.preco_unitario)
        else:
            tam = str(it.get("tamanho", "")).upper()
            if tam not in PRECOS_MARMITA:
                raise ValueError(f"tamanho inválido em {r.nome}")
            pu = getattr(r, f"preco_{tam.lower()}")
            pu = PRECOS_MARMITA[tam] if pd.isna(pu) else float(pu)
            ac = ", ".join(acomp_ok[a.lower()] for a in it.get("acompanhamentos", []) if str(a).lower() in acomp_ok)
        itens.append({
            "cardapio_id": int(r.id), "nome_item": r.nome, "categoria": r.categoria, "tamanho": tam,
            "acompanhamentos": ac, "quantidade": q, "preco_unitario": pu, "subtotal": round(pu * q, 2)
        })
        total += pu * q
    if not itens:
        raise ValueError("pedido sem itens")
    mod = "Entrega" if str(dados.get("modalidade", "")).lower().startswith("entrega") else "Retirada"
    pag = {"pix": "Pix", "crédito": "Crédito", "credito": "Crédito", "débito": "Débito", "debito": "Débito"}.get(
        str(dados.get("pagamento", "")).lower()
    )
    if not pag:
        raise ValueError("forma de pagamento inválida")
    pedido = {
        "cliente_nome": "Cliente WhatsApp", "telefone": telefone, "modalidade": mod,
        "endereco": dados.get("endereco") if mod == "Entrega" else "Retirada no balcão",
        "forma_pagamento": pag, "observacoes": dados.get("observacoes", ""),
        "total": round(total, 2), "status": "Pendente"
    }
    return pedido, itens


def pagina_ia():
    st.title("Atendente virtual (simulador WhatsApp)")
    chave = segredo("OPENAI_API_KEY")
    if not chave or chave.startswith("COLE"):
        st.warning("Informe OPENAI_API_KEY em .streamlit/secrets.toml ou no arquivo .env para usar o atendente.")
        return

    s = st.session_state
    s.setdefault("chat", [])
    s.setdefault("chat_fim", None)

    c1, c2 = st.columns(2)
    tel = c1.text_input("Telefone do cliente (simulado)", "(11) 99999-0000")
    if c2.button("Nova conversa", use_container_width=True):
        s.chat, s.chat_fim = [], None
        st.rerun()

    for m in s.chat:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])

    limite_atingido = len(s.chat) >= MAX_MSGS_CHAT
    if s.chat_fim == "pedido":
        st.success("Conversa encerrada: pedido registrado. Veja em Pedidos.")
    elif s.chat_fim == "humano":
        st.warning("Atendimento transferido para a equipe humana.")
    elif limite_atingido:
        st.warning("Limite de 40 mensagens atingido nesta simulação. Clique em 'Nova conversa'.")

    msg = st.chat_input(
        "Escreva como se fosse o cliente (máx. 300 caracteres)",
        disabled=bool(s.chat_fim) or limite_atingido,
        max_chars=MAX_CHARS_CHAT
    )
    if not msg:
        return

    msg = msg[:MAX_CHARS_CHAT]
    with st.chat_message("user"):
        st.markdown(msg)
    s.chat.append({"role": "user", "content": msg})

    card = carregar_cardapio()
    try:
        from openai import OpenAI
        with st.spinner("Digitando..."):
            r = OpenAI(api_key=chave).chat.completions.create(
                model="gpt-4o-mini",
                temperature=0.3,
                max_tokens=500,
                messages=[{"role": "system", "content": montar_prompt(card)}] + s.chat
            )
    except Exception as e:
        s.chat.pop()
        st.error(f"Falha ao falar com a OpenAI: {e}")
        return
   
    texto = r.choices[0].message.content or ""
    achado = re.search(r"<PEDIDO>(.*?)</PEDIDO>", texto, re.S)
    limpo = re.sub(r"<PEDIDO>.*?</PEDIDO>", "", texto, flags=re.S)
    confirmado, humano = "[PEDIDO_CONFIRMADO]" in texto, "[CHAMAR_HUMANO]" in texto
    limpo = limpo.replace("[PEDIDO_CONFIRMADO]", "").replace("[CHAMAR_HUMANO]", "").strip()
    extra = ""

    if confirmado and achado:
        try:
            pedido, itens = montar_pedido(json.loads(achado.group(1)), card, tel)
            pid = registrar_pedido(pedido, itens)
            s.chat_fim = "pedido"
            st.toast(f"Pedido #{pid} registrado.", icon="🔥")
            if pedido["forma_pagamento"] == "Pix":
                extra = f"\n\nPix (código de teste): `PIX-SIMULADO-{pid:05d}-{pedido['total']:.2f}`"
        except Exception as e:
            s.chat_fim = "humano"
            extra = "\n\nNão consegui registrar o pedido. Vou chamar a equipe para te ajudar."
            st.error(f"Pedido não registrado: {e}")
    elif humano:
        s.chat_fim = "humano"
        st.toast("Cliente transferido para atendimento humano.", icon="🙏")

    s.chat.append({"role": "assistant", "content": limpo + extra})
    st.rerun()


def main():
    user = verificar_sessao()
    if not user:
        return tela_login()

    paginas = (
        ["O que tem hoje", "Editar cardápio", "Pedidos", "Relatórios", "Atendente IA"]
        if user["papel"] == "admin"
        else ["O que tem hoje", "Editar cardápio", "Pedidos", "Atendente IA"]
    )

    with st.sidebar:
        st.markdown('<div class="marca">Brasinha<small>Marmitas caseiras</small></div>', unsafe_allow_html=True)
        st.write("")
        pagina = st.radio("Menu", paginas, label_visibility="collapsed")
        filtro = "Todas"
        if pagina == "Editar cardápio":
            filtro = st.radio("Categoria", ["Todas"] + list(CATEGORIAS.values()))
        st.divider()
        if USANDO_SENHA_PADRAO:
            st.warning("⚠️ Senha padrão ativa. Altere em `.streamlit/secrets.toml` antes de entregar.")
        st.caption(f"{user['nome']} ({'administrador' if user['papel'] == 'admin' else 'operação'})")
        st.caption("Banco: Supabase" if SB else "Banco: simulação local (dados somem ao recarregar)")
        if st.button("Sair", use_container_width=True):
            st.session_state.pop("user", None)
            st.rerun()

    {
        "O que tem hoje": pagina_hoje,
        "Editar cardápio": lambda: pagina_editar_cardapio(filtro),
        "Pedidos": pagina_pedidos,
        "Relatórios": pagina_relatorios,
        "Atendente IA": pagina_ia
    }[pagina]()


main()
