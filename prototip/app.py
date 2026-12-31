"""Streamlit arayüzü: uv run streamlit run app.py"""

from __future__ import annotations

import re
import uuid
from datetime import date, timedelta

import streamlit as st
from langgraph.types import Command

import llm
import orkestrator

st.set_page_config(page_title="İhale asistanı", layout="wide")

DUGUMLER = [
    ("tara", "Tarayıcı\nkod"),
    ("oku", "İlan okuyucu\nLLM · ilan başına paralel"),
    ("dogrula", "Doğrulayıcı\nkod · birebir alıntı"),
    ("elestir", "Eleştirmen\nLLM · ilan başına paralel"),
    ("orkestre", "Orkestratör\nLLM · yeniden okuma kararı"),
    ("ele", "Ön eleme\nLLM · firma × ilan"),
    ("sirala", "Sıralama\nkod"),
    ("raporla", "Raporlayıcı\nLLM · firma başına"),
    ("insan", "Kullanıcı seçimi\ninsan onayı"),
]
KARAR_ETIKET = {"incele": ":green-badge[incele]", "belki": ":orange-badge[belki]", "uygun_degil": ":gray-badge[uygun değil]"}
DURUM_ETIKET = {"karsilaniyor": "karşılanıyor", "eksik": "eksik", "belirsiz": "belirsiz"}


def t(metin) -> str:
    """LLM çıktısını ve ilan metnini düz metin olarak göstermek için markdown'ı etkisizleştirir.

    İlanlar dışarıdan geldiği için içlerinde modele yönelik talimat olabilir. Bu yüzden modelin
    ürettiği link ve görseller işlenmez, adresler kaldırılır.
    """
    metin = str(metin or "")[:5000]  # arayüzde gösterilen hiçbir alan bundan uzun değil
    metin = re.sub(r"(?i)\b(?:[a-z][a-z0-9+.\-]{0,20}://|www\.)\S+", "(bağlantı kaldırıldı)", metin)
    metin = re.sub(r"[^\s@]{1,64}@[^\s@]{1,253}", "(bağlantı kaldırıldı)", metin)
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|<>~^$:])", r"\\\1", metin)


RG_ONEK = "https://www.resmigazete.gov.tr/"


def graf_dot(aktif: str | None, biten: set[str], okuma_turu: int = 1) -> str:
    """Akış çizimi (HTML). Ad tarihsel: önce Graphviz DOT üretiyordu."""
    murekkep, soluk, vurgu, cizgi = "#1d1b26", "#8a8794", "#4b3fa8", "#dcdad4"

    def kutu(ad: str, etiket: str) -> str:
        ust, _, alt = etiket.partition("\n")
        if ad == aktif:
            zemin, kenar, nokta, yazi = "#efedfb", vurgu, vurgu, murekkep
        elif ad in biten:
            zemin, kenar, nokta, yazi = "#ffffff", cizgi, vurgu, murekkep
        else:
            zemin, kenar, nokta, yazi = "#ffffff", cizgi, "#d4d2cc", soluk
        return (f'<div style="background:{zemin};border:1px solid {kenar};border-radius:10px;'
                f'padding:9px 12px;min-width:132px">'
                f'<div style="display:flex;align-items:center;gap:7px;font-weight:600;font-size:15px;color:{yazi}">'
                f'<span style="width:8px;height:8px;border-radius:50%;background:{nokta};flex:none"></span>{ust}</div>'
                f'<div style="font-size:12px;color:{soluk};margin:2px 0 0 15px">{alt}</div></div>')

    ok = (f'<svg width="18" height="10" viewBox="0 0 18 10" aria-hidden="true"><path d="M0 5h15M11 1l4 4-4 4" '
          f'fill="none" stroke="{cizgi}" stroke-width="1.5"/></svg>')
    satir = '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:6px 0">'
    d = dict(DUGUMLER)
    renk = vurgu if okuma_turu > 1 else soluk
    dongu = (f"Yeniden okuma: tur {okuma_turu}" if okuma_turu > 1
             else "Sorun varsa Orkestratör ilanı İlan okuyucuya geri gönderir ya da işaretleyip kabul eder (en fazla 2 tur).")
    ust = ok.join(kutu(a, d[a]) for a in ("tara", "oku", "dogrula", "elestir", "orkestre"))
    alt = ok.join(kutu(a, d[a]) for a in ("ele", "sirala", "raporla", "insan"))
    return (f"{satir}{ust}</div>"
            f'<div style="font-size:12.5px;color:{renk};margin:2px 0 8px">{dongu}</div>'
            f"{satir}{alt}</div>")


def yeni_oturum():
    st.session_state.graf = orkestrator.grafik_kur()
    st.session_state.ayar = {
        "configurable": {"thread_id": str(uuid.uuid4())},
        "max_concurrency": orkestrator.PARALELLIK, "recursion_limit": orkestrator.RECURSION_LIMIT,
    }
    st.session_state.olaylar = []
    st.session_state.bitti = False
    st.session_state.secimler = None
    st.session_state.cizim = graf_dot(None, set())


def akisi_calistir(girdi, cizim, kayit):
    biten: set[str] = set()
    tur = 1
    for parca in st.session_state.graf.stream(girdi, st.session_state.ayar, stream_mode="updates"):
        for dugum, guncelleme in parca.items():
            if dugum == "__interrupt__":
                continue
            biten.add(dugum)
            guncelleme = guncelleme or {}
            tur = max([tur, *guncelleme.get("okuma_turu", {}).values()])
            for olay in guncelleme.get("olaylar", []):
                st.session_state.olaylar.append(t(olay))  # olay metni agent adıyla başlar
                kayit.markdown(st.session_state.olaylar[-1])
            sonraki = st.session_state.graf.get_state(st.session_state.ayar).next
            st.session_state.cizim = graf_dot(sonraki[0] if sonraki else None, biten, tur)
            cizim.markdown(st.session_state.cizim, unsafe_allow_html=True)
    sonraki = st.session_state.graf.get_state(st.session_state.ayar).next
    st.session_state.cizim = graf_dot(sonraki[0] if sonraki else None, biten if sonraki else {d for d, _ in DUGUMLER}, tur)
    cizim.markdown(st.session_state.cizim, unsafe_allow_html=True)


# ------------------------------------------------------------------ yan panel
with st.sidebar:
    st.header("Tarama ayarları")
    bitis = st.date_input("Bitiş tarihi", value=date.today())
    gun = st.slider("Kaç gün geriye", 1, 30, 3)
    tum = orkestrator.firma_listesi()
    adlar = {f: orkestrator.firma_yukle(f)["unvan"] for f in tum}
    firmalar = st.multiselect("Firmalar (uydurma)", tum, default=tum, format_func=lambda f: adlar[f])
    limit = st.number_input("En fazla ilan (0 = sınırsız)", 0, 500, 0)
    st.caption(f"LLM: `{llm.BACKEND}` · model `{llm.MODEL}` · effort `{llm.EFFORT}`")
    basla = st.button("Taramayı başlat", type="primary", disabled=not firmalar)

st.title("İhale asistanı")
st.caption("Resmi Gazete ihale ilanlarını okur, her uydurma firma için uygunluğa göre sıralar. "
           "Başvuru yapmaz; son karar her zaman kullanıcınındır.")

if "graf" not in st.session_state:
    yeni_oturum()

cizim = st.empty()
cizim.markdown(st.session_state.cizim, unsafe_allow_html=True)
kayit_kutusu = st.container(height=200)
for olay in st.session_state.olaylar:
    kayit_kutusu.markdown(olay)

if basla:
    yeni_oturum()
    kayit_kutusu.empty()
    girdi = {"gun": gun, "bitis": bitis.isoformat(), "limit": limit or None, "firmalar": firmalar}
    with st.spinner("Agent'lar çalışıyor..."):
        akisi_calistir(girdi, cizim, kayit_kutusu)

durum = st.session_state.graf.get_state(st.session_state.ayar)
listeler = durum.values.get("listeler") if durum and durum.values else None

if listeler:
    st.divider()
    secilenler: list[str] = []
    sekmeler = st.tabs([adlar.get(f, f) for f in listeler])
    for sekme, (firma_id, satirlar) in zip(sekmeler, listeler.items()):
        with sekme:
            incele = sum(s["karar"] == "incele" for s in satirlar)
            belki = sum(s["karar"] == "belki" for s in satirlar)
            st.markdown(f"**{len(satirlar)}** ilan · :green-badge[{incele} incele] :orange-badge[{belki} belki]")
            rapor = (durum.values.get("raporlar") or {}).get(firma_id)
            if rapor:
                konular = {s["kimlik"]: s["konu"] for s in satirlar}
                with st.container(border=True):
                    st.markdown("#### Raporlayıcı brifingi")
                    st.markdown(t(rapor["ozet"]))
                    for n, o in enumerate(rapor["oncelikli_ihaleler"], 1):
                        st.markdown(f"**{n}\\. {t(konular.get(o['kimlik'], o['kimlik']))}**  \n{t(o['neden'])}  \n"
                                    f"Sonraki adım: *{t(o['sonraki_adim'])}*"
                                    + (f"  \nEksik/belirsiz: {t('; '.join(o['eksikler']))}" if o["eksikler"] else ""))
                    if rapor["ortak_eksikler"]:
                        st.markdown("**Ortak eksikler:** " + t("; ".join(rapor["ortak_eksikler"])))
                    if rapor["uyarilar"]:
                        st.markdown("**Dikkat**\n" + "".join(f"\n- {t(u)}" for u in rapor["uyarilar"]))
            for s in satirlar:
                baslik = f"{s['puan']:>3} · {KARAR_ETIKET[s['karar']]} · {t(s['konu'])}"
                with st.expander(baslik, expanded=s["karar"] == "incele"):
                    a, b = st.columns([3, 1])
                    a.markdown(f"**İdare:** {t(s['idare'])}  \n**İl:** {t(s['il']) or '-'}  \n"
                               f"**İhale tarihi:** {t(s['ihale_tarihi']) or '-'}")
                    a.markdown(f"**Gerekçe:** {t(s['gerekce'])}")
                    if s["url"] and s["url"].startswith(RG_ONEK):  # adres tarayıcıdan gelir, LLM'den değil
                        a.markdown(f"[İlanın aslı (Resmi Gazete)]({s['url']})")
                    elestiri, ed = s.get("elestirmen_sorunlari", []), s.get("elestirmen_durumu", "atlandi")
                    alinti = (":red-badge[bazıları metinde yok]" if s["dogrulanamayan_alintilar"]
                              else ":green-badge[hepsi metinde birebir]")
                    elestirmen = {"onay": ":green-badge[onayladı]", "itiraz": ":orange-badge[itiraz etti]",
                                  "hata": ":orange-badge[çalışamadı]"}.get(ed, ":gray-badge[çalıştırılmadı]")
                    dogrulama = f"**Doğrulama**  \nAlıntılar {alinti}  \nEleştirmen {elestirmen}"
                    if s["okuma_turu"] > 1:
                        dogrulama += f"  \n:violet-badge[{s['okuma_turu']}. turda yeniden okundu]"
                    if ed == "itiraz":
                        dogrulama += "".join(f"\n- {t(e)}" for e in elestiri)
                    elif ed == "hata":
                        dogrulama += "  \n:gray[Yalnızca birebir aramayla doğrulandı.]"
                    b.markdown(dogrulama)
                    if s["eslesmeler"]:
                        st.markdown("**Kriter eşleşmeleri**")
                        st.table([{"Durum": DURUM_ETIKET[e["durum"]], "Kriter": e["kriter"], "Dayanak": e["dayanak"]}
                                  for e in s["eslesmeler"]])
                    if s["kriterler"]:
                        with st.popover("İlandaki alıntılar"):
                            for k in s["kriterler"]:
                                st.markdown(f"- *{t(k['tur'])}*: „{t(k['alinti'])}“")
                    if not st.session_state.bitti and b.checkbox("İlgileniyorum", key=f"sec-{firma_id}-{s['kimlik']}"):
                        secilenler.append(f"{firma_id}|{s['kimlik']}")

    if durum.next and not st.session_state.bitti:
        if st.button(f"Seçimi onayla ({len(secilenler)} ihale)", type="primary"):
            akisi_calistir(Command(resume=secilenler), cizim, kayit_kutusu)
            st.session_state.bitti = True
            st.session_state.secimler = secilenler
            st.rerun()
    if st.session_state.bitti:
        st.success(f"{len(st.session_state.secimler)} ihale seçildi. Sonraki aşama: şartnameyi EKAP'tan "
                   "indirip yükleyin (bu prototipte yok).")
        for s in st.session_state.secimler:
            st.markdown(f"- `{s}`")