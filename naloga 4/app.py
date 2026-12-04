# streamlit aplikacija
from datetime import datetime
import sqlite3
from urllib.parse import urlsplit
from uuid import uuid4

import streamlit as st #iz python kode naredi spletni vmesnik

from modeli import NastavitveKampanje, KontekstGeneriranja
from grpc_client import NapakaGRPC, ustvari_osnutek, pridobi_stran, generiraj_skupino, preveri_skupino, izvozi_osnutek
from obvestila import preberi_obvestila


@st.fragment(run_every="2s")
def prikazi_obvestila(id_kampanje):
    st.subheader("Obvestila o dogodkih")
    for ime in st.session_state.nepotrjene_objave:
        st.warning(f"RabbitMQ ni potrdil objave dogodka za skupino »{ime}«.")
    try:
        obvestila = preberi_obvestila(id_kampanje)
    except sqlite3.Error:
        st.warning("Branje obvestil trenutno ni mogoče.")
        return
    if not obvestila:
        st.caption("Za to kampanjo še ni obdelanih obvestil.")
    for cas, ime, besedilo in obvestila:
        lokalni_cas = datetime.fromisoformat(cas).astimezone()
        st.caption(f"{lokalni_cas:%d.%m.%Y %H:%M:%S %Z} · {ime}")
        st.text(besedilo)


st.set_page_config(page_title="AI generator Google Ads kampanj", page_icon="📊", layout="wide")
st.title("AI generator Google Ads kampanj")

if "kampanja" not in st.session_state:
    st.session_state.kampanja = None
if "pregledi" not in st.session_state:
    st.session_state.pregledi = {}
if "id_kampanje" not in st.session_state:
    st.session_state.id_kampanje = str(uuid4())
    st.session_state.nepotrjene_objave = []

if st.session_state.kampanja is None:
    st.header("1. Ustvari kampanjo")
    with st.form("kampanja_obrazec"):
        ime = st.text_input("Ime kampanje")
        a, b = st.columns(2)
        with a:
            cilj = st.selectbox("Cilj oglaševanja", ["Potencialne stranke", "Prodaja", "Promet na spletno stran"])
            lokacija = st.text_input("Ciljna lokacija", value="Slovenija")
            jezik = st.selectbox("Jezik oglasov", ["Slovenščina", "Angleščina", "Nemščina", "Hrvaščina", "Italijanščina"])
        with b:
            ciljna_skupina = st.text_input("Ciljna skupina (neobvezno)")
            ton = st.selectbox("Ton komunikacije", ["Profesionalen", "Prijazen", "Sproščen", "Prepričljiv", "Nevtralen"])
        dodatna_navodila = st.text_area("Navodila za celotno kampanjo (neobvezno)")
        oddaj = st.form_submit_button("Ustvari kampanjo", type="primary")

    if oddaj:
        if not ime.strip() or not lokacija.strip():
            st.error("Ime kampanje in ciljna lokacija sta obvezna.")
        else:
            nastavitve = NastavitveKampanje(
                ime=ime.strip(), cilj=cilj, lokacija=lokacija.strip(), jezik=jezik,
                ciljna_skupina=ciljna_skupina.strip(), ton=ton,
                dodatna_navodila=dodatna_navodila.strip(),
            )
            try:
                osnutek = ustvari_osnutek(nastavitve)
            except Exception as napaka:
                st.error(str(napaka) if isinstance(napaka, NapakaGRPC) else "Kampanje ni mogoče ustvariti. Preveri podatke in zagon gRPC strežnika.")
            else:
                st.session_state.kampanja = osnutek
                st.session_state.izvoz = None
                st.session_state.prikazi_obrazec_skupine = False
                st.rerun()
else:
    osnutek = st.session_state.kampanja
    st.header(f"Kampanja: {osnutek.nastavitve.ime}")
    st.write(
        f"**Cilj:** {osnutek.nastavitve.cilj}  |  "
        f"**Lokacija:** {osnutek.nastavitve.lokacija}  |  "
        f"**Jezik:** {osnutek.nastavitve.jezik}"
    )
    st.write(f"**Število skupin oglasov:** {len(osnutek.skupine_oglasov)}")
    prikazi_obvestila(st.session_state.id_kampanje)

    st.subheader("Skupine oglasov")
    for i, skupina in enumerate(osnutek.skupine_oglasov, start=1):
        with st.expander(f"{i}. {skupina.ime}", expanded=True):
            st.write("**Tema:**", skupina.tema)
            st.markdown("#### Ključne besede")
            st.dataframe(
                [{"Ključna beseda": k.besedilo, "Ujemanje": k.ujemanje,
                  "Razlog": k.razlog} for k in skupina.kljucne_besede],
                use_container_width=True, hide_index=True,
            )
            #poslovna logika: vsaka skupina ima 1 oglas oz. rsa
            oglas = skupina.oglasi[0]
            st.markdown("#### Responsive Search Ad")
            st.write("**Končni URL:**", oglas.koncni_url)
            st.write("**Prikazni poti:**", oglas.prikazna_pot1, "/", oglas.prikazna_pot2)
            st.markdown("**Naslovi:**")
            st.dataframe(
                [{"Naslov": n, "Znaki": len(n)} for n in oglas.naslovi],
                use_container_width=True, hide_index=True,
            )
            st.markdown("**Opisi:**")
            st.dataframe(
                [{"Opis": o, "Znaki": len(o)} for o in oglas.opisi],
                use_container_width=True, hide_index=True,
            )
            st.markdown("**Tehnični pregled prek poimenovane cevi**")
            pregled = st.session_state.pregledi.get(skupina.ime)
            if pregled is None or not pregled.izveden:
                if st.button("Ponovi tehnični pregled", key=f"pregled_{i}"):
                    try:
                        with st.spinner("Preverjanje oglasa ..."):
                            pregled = preveri_skupino(skupina)
                        st.session_state.pregledi[skupina.ime] = pregled
                        if pregled.izveden:
                            st.rerun()
                    except NapakaGRPC as napaka:
                        st.error(str(napaka))
                st.warning("Tehničnega preverjanja prek poimenovane cevi ni bilo mogoče izvesti.")
            elif pregled.ustrezen:
                st.success("Oglas je tehnično ustrezen.")
            else:
                st.error("Oglas ni tehnično ustrezen.")
                for napaka in pregled.napake:
                    st.text(napaka)

    if st.button("+ Dodaj skupino oglasov", type="primary"):
        st.session_state.prikazi_obrazec_skupine = True

    if st.session_state.get("prikazi_obrazec_skupine", False):
        st.divider()
        st.subheader("Dodaj eno skupino oglasov")
        with st.form("obrazec_skupine", clear_on_submit=False):
            ime_skupine = st.text_input("Ime skupine oglasov")
            url = st.text_input("Končni URL oglasa / URL ponudbe")
            opis_ponudbe = st.text_area("Opis ponudbe (neobvezno)", help="Pomaga AI natančneje razumeti temo skupine.")
            prednosti = st.text_area("Prednosti ponudbe (neobvezno)")
            navodila_skupine = st.text_area("Dodatna navodila za skupino (neobvezno)")
            generiraj = st.form_submit_button("Generiraj ključne besede in oglas", type="primary")

        if generiraj:
            url = url.strip()
            deli = urlsplit(url)
            if not ime_skupine.strip():
                st.error("Vnesi ime skupine oglasov.")
            elif deli.scheme not in ("http", "https") or not deli.netloc:
                st.error("Vnesi veljaven URL s https:// ali http://.")
            elif any(s.ime.casefold() == ime_skupine.strip().casefold() for s in osnutek.skupine_oglasov):
                st.error("Skupina s tem imenom že obstaja.")
            else:
                try:
                    with st.spinner("Pridobivam vsebino spletne strani ..."):
                        stran = pridobi_stran(url)
                    kontekst = KontekstGeneriranja(
                        nastavitve=osnutek.nastavitve,
                        strani=[stran],
                        ime_skupine=ime_skupine.strip(),
                        opis_ponudbe=opis_ponudbe.strip(),
                        prednosti=prednosti.strip(),
                        navodila_skupine=navodila_skupine.strip(),
                    )
                    with st.spinner("Generiranje ključnih besed in oglasa ..."):
                        stanje = st.empty()
                        skupina, pregled = generiraj_skupino(
                            kontekst, prikazi_stanje=stanje.info, s_pregledom=True,
                            id_kampanje=st.session_state.id_kampanje,
                            ob_nepotrjeni_objavi=st.session_state.nepotrjene_objave.append,
                        )
                        stanje.success("Skupina je uspešno ustvarjena.")
                    #posodobitev osnutka šele po uspešnem zaključku streaminga
                    novi_osnutek = osnutek.model_copy(deep=True)
                    novi_osnutek.skupine_oglasov.append(skupina)
                    st.session_state.kampanja = novi_osnutek
                    st.session_state.pregledi[skupina.ime] = pregled
                    st.session_state.izvoz = None
                    st.session_state.prikazi_obrazec_skupine = False
                    st.rerun()
                except Exception as napaka:
                    st.error(str(napaka) if isinstance(napaka, NapakaGRPC) else "Skupina ni bila dodana. Preveri vhodne podatke in strežniško konfiguracijo.")
                    st.info("Kampanja in že uspešno ustvarjene skupine so ohranjene. Poskusi ponovno.")

    if osnutek.skupine_oglasov:
        st.divider()
        #izvoz se pridobi samo na uporabniško zahtevo
        if st.session_state.get("izvoz") is None:
            if st.button("Pripravi JSON osnutek za prenos"):
                try:
                    st.session_state.izvoz = izvozi_osnutek(osnutek)
                except Exception as napaka:
                    st.error(str(napaka) if isinstance(napaka, NapakaGRPC) else "JSON osnutka ni mogoče pripraviti. Poskusi ponovno.")
        izvoz = st.session_state.get("izvoz")
        if izvoz is not None:
            st.download_button(
                "Prenesi JSON osnutek kampanje",
                data=izvoz.json_vsebina,
                file_name=izvoz.ime_datoteke,
                mime=izvoz.mime_tip,
            )

    st.divider()
    if st.button("Začni novo kampanjo"):
        st.session_state.kampanja = None
        st.session_state.pregledi = {}
        st.session_state.id_kampanje = str(uuid4())
        st.session_state.nepotrjene_objave = []
        st.session_state.izvoz = None
        st.session_state.prikazi_obrazec_skupine = False
        st.rerun()
