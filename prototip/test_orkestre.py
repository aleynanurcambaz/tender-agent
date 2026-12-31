"""Orkestratör düğümünün testi. LLM çağırmaz: agent'lar sahte fonksiyonlarla değiştirilir.

Çalıştırma: uv run python test_orkestre.py
"""
import tempfile
from pathlib import Path

import agentlar
import kaynaklar
import llm
import orkestrator

GERCEK_ELESTIR = agentlar.elestir  # testler agentlar.elestir'i sahtesiyle değiştirir
METIN = "Ihale ilani. Gecici teminat yuzde uc. Benzer is: bilgisayar."


def _ilanlar(kimlikler):
    return [kaynaklar.Ilan(kimlik=k, kaynak="test", tarih="2026-12-10", baslik=k, metin=METIN, url=None)
            for k in kimlikler]


def _ozet(kimlik: str, alinti: str, aciklama: str = "teminat") -> agentlar.IlanOzeti:
    return agentlar.IlanOzeti(
        teklif_alinan_ihale_mi=kimlik != "B", ilan_turu="mal_alimi", idare="Test idaresi", konu=kimlik,
        il=None, ihale_tarihi=None, ikn=None,
        kriterler=[agentlar.Kriter(tur="teminat", aciklama=aciklama, esik=None, alinti=alinti)],
    )


def _onayla(ozet, ilan, kontrol):
    return agentlar.ElestirmenKarari(onay=True, sorunlar=[])


def calistir(orkestrator_cevabi, kimlikler=("A", "B", "C"), elestirmen=_onayla, oku_ozel=None):
    """Grafı sahte agent'larla bir kez çalıştırır; okuma çağrılarını ve son durumu döndürür."""
    orkestrator.SONUC = Path(tempfile.mkdtemp())  # her senaryo boş önbellekle başlar
    okumalar, orkestratore_gidenler = [], []

    def oku(ilan, geribildirim=None):
        okumalar.append((ilan.kimlik, geribildirim))
        # A ve B ilk okumada metinde olmayan bir alıntı üretir
        if oku_ozel:
            return oku_ozel(ilan, geribildirim)
        hatali = ilan.kimlik in ("A", "B") and geribildirim is None
        return _ozet(ilan.kimlik, "UYDURMA ALINTI" if hatali else "Gecici teminat")

    def orkestre_et(sorunlu):
        orkestratore_gidenler.append(sorted(s["kimlik"] for s in sorunlu))
        return orkestrator_cevabi()

    kaynaklar.topla = lambda *_a, **_k: _ilanlar(kimlikler)
    agentlar.ilan_oku = oku
    agentlar.orkestre_et = orkestre_et
    agentlar.elestir = elestirmen
    agentlar.on_eleme = lambda ozet, firma: agentlar.OnEleme(
        is_alani_uyumu="uyumsuz", eslesmeler=[], puan=5, karar="uygun_degil", gerekce="test")

    graf = orkestrator.grafik_kur()
    ayar = {"configurable": {"thread_id": "test"}}
    for _ in graf.stream({"gun": 1, "firmalar": ["bilisim"]}, ayar, stream_mode="updates"):
        pass
    durum = graf.get_state(ayar)
    return okumalar, orkestratore_gidenler, durum


def test_kararlar_uygulanir():
    K = agentlar.IlanYonlendirme

    def cevap():
        return agentlar.OrkestratorKarari(kararlar=[
            K(kimlik="A", karar="yeniden_oku", ek_talimat="Madde metninden aynen kopyala.", gerekce="ihale"),
            K(kimlik="B", karar="kabul_et", ek_talimat="", gerekce="satış ilanı"),
            K(kimlik="Z", karar="yeniden_oku", ek_talimat="", gerekce="uydurma kimlik"),
        ])

    okumalar, giden, durum = calistir(cevap)
    yeniden = [(k, g) for k, g in okumalar if g is not None]
    assert giden == [["A", "B"]], giden  # yalnız sorunlu ilanlar, ikinci turda tekrar sorulmaz
    assert [k for k, _ in yeniden] == ["A"], yeniden  # B kabul edildi, Z yok sayıldı
    assert "Madde metninden aynen kopyala." in yeniden[0][1]  # ek talimat okuyucuya ulaştı
    assert durum.values["okuma_turu"] == {"A": 2, "B": 1, "C": 1}
    assert durum.values["dogrulama"]["B"] == ["UYDURMA ALINTI"]  # raporda işaretli kalır
    assert durum.next == ("insan",)


def test_llm_hatasinda_yeniden_okunur():
    def cevap():
        raise llm.LLMHatasi("test hatası")

    okumalar, _, durum = calistir(cevap)
    assert sorted(k for k, g in okumalar if g is not None) == ["A", "B"]
    assert durum.values["okuma_turu"] == {"A": 2, "B": 2, "C": 1}
    assert durum.next == ("insan",)


def test_sorun_yoksa_llm_cagrilmaz():
    okumalar, giden, durum = calistir(lambda: None, kimlikler=("C",))
    assert giden == [], giden
    assert okumalar == [("C", None)]
    assert durum.next == ("insan",)


def test_elestirmen_sorunu_yeniden_okutur():
    elestirilenler = []

    def oku(ilan, geribildirim):  # alıntı metinde var; ikinci okumada açıklama düzelir
        return _ozet(ilan.kimlik, "Gecici teminat", "teminat" if geribildirim is None else "gecici teminat")

    def elestirmen(ozet, ilan, kontrol):
        elestirilenler.append((ilan.kimlik, ozet.kriterler[0].aciklama))
        sorunlu = ozet.kriterler[0].aciklama == "teminat"
        return agentlar.ElestirmenKarari(onay=not sorunlu, sorunlar=[
            agentlar.KriterSorunu(kriter_no=0, sorun="oran alıntıda yok")] if sorunlu else [])

    K = agentlar.IlanYonlendirme
    okumalar, giden, durum = calistir(
        lambda: agentlar.OrkestratorKarari(kararlar=[K(kimlik="C", karar="yeniden_oku", ek_talimat="", gerekce="x")]),
        kimlikler=("B", "C"), elestirmen=elestirmen, oku_ozel=oku)
    assert ("B", "teminat") not in elestirilenler, elestirilenler  # satış ilanı: critic çağrılmaz
    assert durum.values["elestiri_durum"] == {"B": "atlandi", "C": "onay"}
    assert giden == [["C"]], giden
    yeniden = [g for k, g in okumalar if k == "C" and g is not None]
    assert len(yeniden) == 1 and "Eleştirmen" in yeniden[0] and "oran alıntıda yok" in yeniden[0]
    assert durum.values["elestiri"]["C"] == []  # ikinci okuma onaylandı
    assert durum.values["okuma_turu"]["C"] == 2
    assert durum.next == ("insan",)


def test_elestirmen_hatasi_akisi_durdurmaz():
    def elestirmen(ozet, ilan, kontrol):
        raise llm.LLMHatasi("critic çöktü")

    okumalar, giden, durum = calistir(lambda: None, kimlikler=("C",), elestirmen=elestirmen)
    assert giden == [] and okumalar == [("C", None)]
    assert "elestiri|C" in durum.values["hatalar"]
    assert durum.values["elestiri_durum"]["C"] == "hata"  # onaylanmış sayılmaz
    satir = durum.values["listeler"]["bilisim"][0]
    assert satir["elestirmen_durumu"] == "hata"
    assert durum.next == ("insan",)


def test_elestirmen_uydurma_kriter_numarasini_atar():
    eski = llm.yapilandirilmis
    llm.yapilandirilmis = lambda *_a: agentlar.ElestirmenKarari(onay=False, sorunlar=[
        agentlar.KriterSorunu(kriter_no=7, sorun="uydurma")])
    try:
        karar = GERCEK_ELESTIR(_ozet("C", "Gecici teminat"), _ilanlar(["C"])[0], [0])
    finally:
        llm.yapilandirilmis = eski
    assert karar.sorunlar == [] and karar.onay


def test_on_eleme_kurali_kodla_zorlanir():
    # iş alanı uyumsuzken yüksek puan ve puanla çelişen karar düzeltilir
    eleme, duzeltme = orkestrator.kurallari_uygula(
        {"is_alani_uyumu": "uyumsuz", "eslesmeler": [], "puan": 65, "karar": "incele", "gerekce": "x"})
    assert (eleme["puan"], eleme["karar"]) == (15, "uygun_degil") and duzeltme
    eleme, duzeltme = orkestrator.kurallari_uygula(
        {"is_alani_uyumu": "uyumlu", "eslesmeler": [], "puan": 65, "karar": "uygun_degil", "gerekce": "x"})
    assert eleme["karar"] == "incele" and duzeltme
    eleme, duzeltme = orkestrator.kurallari_uygula(
        {"is_alani_uyumu": "kismen", "eslesmeler": [], "puan": 45, "karar": "belki", "gerekce": "x"})
    assert eleme["karar"] == "belki" and duzeltme is None  # kurala uyan karara dokunulmaz


def test_llm_bicim_hatasi_llmhatasina_doner():
    import json
    import subprocess
    eski_arka, eski_cli = llm.BACKEND, llm._claude_cli
    denemeler = []

    def bozuk(*_a):
        denemeler.append(1)
        if len(denemeler) == 1:
            raise subprocess.TimeoutExpired("claude", 600)
        raise json.JSONDecodeError("bozuk", "", 0)

    llm.BACKEND, llm._claude_cli = "claude-cli", bozuk
    try:
        try:
            llm.yapilandirilmis("s", "k", agentlar.ElestirmenKarari)
            assert False, "LLMHatasi bekleniyordu"
        except llm.LLMHatasi as e:
            assert "HATA" in str(e)  # hata mesajı ne olduğunu ve sonucunu söyler
    finally:
        llm.BACKEND, llm._claude_cli = eski_arka, eski_cli
    assert len(denemeler) == llm.DENEME  # geçici hata bir kez yeniden denendi, sonsuz döngü yok


if __name__ == "__main__":
    for ad, fonksiyon in list(globals().items()):
        if ad.startswith("test_"):
            fonksiyon()
            print(f"geçti: {ad}")