"""LangGraph orkestratörü: ilan taraması ve firma bazında ön eleme.

Akış:
    tara (araç düğümü)
      -> oku x N            paralel İlan okuyucu, her ilan için bir dal (Send API)
      -> dogrula            deterministik doğrulayıcı: alıntılar ilan metninde var mı?
      -> elestir x N        paralel LLM critic: alıntı kriteri gerçekten destekliyor mu? (ayrı bağlam)
      -> orkestre           LLM orkestratör: sorunlu ilanı yeniden okut ya da işaretleyip kabul et
           \\-> oku (yalnız sorunlu ilanlar, geri bildirimle; en fazla MAX_TUR tur, sınır kodda)
      -> ele x (firma x ilan)  paralel Ön eleme
      -> sirala             firma başına puan sıralı liste
      -> raporla x F        paralel Raporlayıcı: firma başına brifing (aday yoksa LLM çağrılmaz)
      -> insan              interrupt: kullanıcı ilgilendiği ihaleleri seçer

Kullanım: grafik_kur() ile derlenmiş grafı al, thread_id vererek stream et.
"""

from __future__ import annotations

import hashlib
import json
import operator
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Annotated, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt

import agentlar
import kaynaklar
import llm

KOK = Path(__file__).parent
SONUC = KOK / "veri" / "sonuclar"
FIRMALAR = KOK / "firmalar"
MAX_TUR = 2  # doğrulayıcı reddederse en fazla bu kadar yeniden okuma
RECURSION_LIMIT = 25  # LangGraph adım tavanı; en uzun yol yaklaşık 13 adım


def birlestir(a: dict, b: dict) -> dict:
    return {**a, **b}


class Durum(TypedDict, total=False):
    # girdi
    gun: int
    bitis: str | None
    limit: int | None
    firmalar: list[str]
    # paralel dallardan birleşen çıktılar
    ilanlar: list[dict]
    ozetler: Annotated[dict[str, dict], birlestir]
    okuma_turu: Annotated[dict[str, int], birlestir]
    dogrulama: Annotated[dict[str, list[str]], birlestir]
    elestiri: Annotated[dict[str, list[str]], birlestir]
    elestiri_durum: Annotated[dict[str, str], birlestir]  # onay | itiraz | atlandi | hata
    yonlendirme: Annotated[dict[str, dict], birlestir]
    elemeler: Annotated[dict[str, dict], birlestir]
    hatalar: Annotated[dict[str, str], birlestir]
    olaylar: Annotated[list[str], operator.add]
    # sonuç
    listeler: dict[str, list[dict]]
    raporlar: Annotated[dict[str, dict], birlestir]
    secimler: list[str]


def firma_yukle(firma_id: str) -> dict:
    return json.loads((FIRMALAR / f"{firma_id}.json").read_text(encoding="utf-8"))


def firma_listesi() -> list[str]:
    return sorted(p.stem for p in FIRMALAR.glob("*.json"))


def _oku_onbellek(kimlik: str) -> Path:
    return SONUC / "ozet" / f"{kimlik}.json"


def _ele_onbellek(firma_id: str, kimlik: str) -> Path:
    return SONUC / "eleme" / firma_id / f"{kimlik}.json"


def _yaz(yol: Path, veri: dict) -> None:
    yol.parent.mkdir(parents=True, exist_ok=True)
    yol.write_text(json.dumps(veri, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- düğümler

def tara(d: Durum) -> dict:
    bitis = date.fromisoformat(d["bitis"]) if d.get("bitis") else None
    ilanlar = kaynaklar.topla(d.get("gun", 3), bitis)
    if d.get("limit"):
        ilanlar = ilanlar[: d["limit"]]
    return {
        "ilanlar": [asdict(i) for i in ilanlar],
        "olaylar": [f"Tarayıcı: {len(ilanlar)} ilan toplandı (Resmi Gazete + elle eklenenler)."],
    }


def oku(p: dict) -> dict:
    """Tek bir ilan için İlan okuyucu agent'ı. Send ile paralel çağrılır."""
    ilan = kaynaklar.Ilan(**p["ilan"])
    tur = p.get("tur", 1)
    yol = _oku_onbellek(ilan.kimlik)
    try:
        if p.get("geribildirim") is None and yol.exists():
            ozet = json.loads(yol.read_text(encoding="utf-8"))
            kaynak = "önbellek"
        else:
            ozet = agentlar.ilan_oku(ilan, p.get("geribildirim")).model_dump()
            _yaz(yol, ozet)
            kaynak = llm.BACKEND
    except llm.LLMHatasi as e:
        return {"hatalar": {ilan.kimlik: str(e)}, "olaylar": [f"İlan okuyucu HATA {ilan.kimlik}: {e}"]}
    return {
        "ozetler": {ilan.kimlik: ozet},
        "okuma_turu": {ilan.kimlik: tur},
        "olaylar": [f"İlan okuyucu ({kaynak}, tur {tur}): {ozet['konu'][:70]}"],
    }


def dogrula(d: Durum) -> dict:
    """Deterministik doğrulayıcı: her kriterin alıntısı ilan metninde birebir geçmeli."""
    ilanlar = {i["kimlik"]: kaynaklar.Ilan(**i) for i in d["ilanlar"]}
    sonuc, olaylar = {}, []
    for kimlik, ozet in d.get("ozetler", {}).items():
        eksik = agentlar.alinti_kontrol(agentlar.IlanOzeti.model_validate(ozet), ilanlar[kimlik])
        sonuc[kimlik] = [k.alinti for k in eksik]
        if eksik:
            olaylar.append(f"Doğrulayıcı: {kimlik} için {len(eksik)} alıntı metinde yok.")
    toplam = sum(len(o["kriterler"]) for o in d.get("ozetler", {}).values())
    hatali = sum(len(v) for v in sonuc.values())
    olaylar.append(f"Doğrulayıcı: {toplam} alıntının {toplam - hatali} tanesi ilan metninde birebir var.")
    return {"dogrulama": sonuc, "olaylar": olaylar}


def _elestir_onbellek(kimlik: str, ozet: dict) -> Path:
    h = hashlib.sha1(json.dumps(ozet, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]
    return SONUC / "elestiri" / f"{kimlik}-{h}.json"


def elestire_dagit(d: Durum) -> list[Send]:
    ilanlar = {i["kimlik"]: i for i in d["ilanlar"]}
    return [
        Send("elestir", {"ilan": ilanlar[k], "ozet": ozet, "eksik": d.get("dogrulama", {}).get(k, [])})
        for k, ozet in d.get("ozetler", {}).items()
    ] or [Send("orkestre", d)]


def elestir(p: dict) -> dict:
    """Tek ilan için LLM critic. Send ile paralel çağrılır; özet değişmediyse önbellekten gelir."""
    ilan, ozet = kaynaklar.Ilan(**p["ilan"]), p["ozet"]
    kontrol = [i for i, k in enumerate(ozet["kriterler"]) if k["alinti"] not in p["eksik"]]
    if not ozet["teklif_alinan_ihale_mi"] or not kontrol:
        # satış/kiralama ön elemede elenir; LLM çağrılmaz ve arayüz bunu "onay" diye göstermez
        return {"elestiri": {ilan.kimlik: []}, "elestiri_durum": {ilan.kimlik: "atlandi"}}
    yol = _elestir_onbellek(ilan.kimlik, ozet)
    try:
        if yol.exists():
            karar = json.loads(yol.read_text(encoding="utf-8"))
        else:
            karar = agentlar.elestir(agentlar.IlanOzeti.model_validate(ozet), ilan, kontrol).model_dump()
            _yaz(yol, karar)
    except llm.LLMHatasi as e:
        # Critic çalışmazsa akış durmaz, ama ilan onaylanmış sayılmaz: durum "hata" olarak raporda görünür.
        # Yeniden okumak bir altyapı hatasını düzeltmeyeceği için orkestratöre sorun olarak gönderilmez.
        return {"elestiri": {ilan.kimlik: []}, "elestiri_durum": {ilan.kimlik: "hata"}, "hatalar": {f"elestiri|{ilan.kimlik}": str(e)},
                "olaylar": [f"Eleştirmen HATA {ilan.kimlik}: {str(e)[:80]}"]}
    kriterler = ozet["kriterler"]
    sorunlar = [f"{kriterler[s['kriter_no']]['aciklama'][:80]}: {s['sorun']}" for s in karar["sorunlar"]]
    olay = (f"Eleştirmen: {ilan.kimlik} onaylandı ({len(kontrol)} kriter)." if not sorunlar
            else f"Eleştirmen: {ilan.kimlik} için {len(sorunlar)} sorun.")
    return {"elestiri": {ilan.kimlik: sorunlar}, "elestiri_durum": {ilan.kimlik: "itiraz" if sorunlar else "onay"},
            "olaylar": [olay]}


def _sorunlar(d: Durum, k: str) -> list[str]:
    """Doğrulayıcının (kod) ve eleştirmenin (LLM) bulduğu sorunlar."""
    return ([f"Alıntı ilan metninde yok: {a}" for a in d.get("dogrulama", {}).get(k, [])]
            + [f"Eleştirmen: {s}" for s in d.get("elestiri", {}).get(k, [])])


def orkestre(d: Durum) -> dict:
    """Hibrit orkestratör: kararı LLM verir, sınırları kod koyar."""
    onceki = d.get("yonlendirme", {})
    # Kod sınırı: yalnız doğrulanamayan, tur sınırına ulaşmamış ve daha önce kabul edilmemiş ilanlar
    adaylar = {
        k: sorunlar for k in d.get("ozetler", {})
        if (sorunlar := _sorunlar(d, k))
        and d["okuma_turu"].get(k, 1) < MAX_TUR
        and onceki.get(k, {}).get("karar") != "kabul_et"
    }
    if not adaylar:
        return {"olaylar": []}  # sorun yoksa LLM çağrılmaz

    ozetler = d.get("ozetler", {})
    girdi = [
        {
            "kimlik": k,
            "konu": ozetler[k]["konu"],
            "teklif_alinan_ihale_mi": ozetler[k]["teklif_alinan_ihale_mi"],
            "okuma_turu": d["okuma_turu"][k],
            "sorunlar": sorunlar,
        }
        for k, sorunlar in adaylar.items()
    ]
    try:
        llm_kararlari = {y.kimlik: y for y in agentlar.orkestre_et(girdi).kararlar}
        kaynak = "LLM"
    except llm.LLMHatasi as e:
        llm_kararlari, kaynak = {}, f"varsayılan, LLM hatası: {str(e)[:60]}"

    yonlendirme, olaylar = {}, []
    for k in adaylar:  # LLM'in uydurduğu kimlikler burada yok sayılır
        y = llm_kararlari.get(k)
        if y is None:  # karar yoksa güvenli varsayılan: bugünkü davranış
            yonlendirme[k] = {"karar": "yeniden_oku", "ek_talimat": "", "gerekce": "Orkestratör karar vermedi."}
        else:
            yonlendirme[k] = {"karar": y.karar, "ek_talimat": y.ek_talimat[:500], "gerekce": y.gerekce}
        olaylar.append(f"Orkestratör ({kaynak}): {k} -> {yonlendirme[k]['karar']}. {yonlendirme[k]['gerekce'][:80]}")
    return {"yonlendirme": yonlendirme, "olaylar": olaylar}

def dogrulama_sonrasi(d: Durum) -> list[Send]:
    """Orkestratörün kararını uygular; tur sınırı kodda kalır."""
    ilanlar = {i["kimlik"]: i for i in d["ilanlar"]}
    yon = d.get("yonlendirme", {})
    yeniden = []
    for k in d.get("ozetler", {}):
        sorunlar = _sorunlar(d, k)
        if not sorunlar or d["okuma_turu"].get(k, 1) >= MAX_TUR:  # LLM bu sınırı aşamaz
            continue
        y = yon.get(k, {"karar": "yeniden_oku", "ek_talimat": ""})
        if y["karar"] != "yeniden_oku":
            continue  # kabul edildi; alıntılar raporda "doğrulanamayan" olarak kalır
        geribildirim = ("Önceki okumada şu sorunlar bulundu. Alıntıları metinden aynen kopyala, kriteri "
                        "alıntıya uydur ya da kriteri çıkar:\n- " + "\n- ".join(sorunlar))
        if y["ek_talimat"]:
            geribildirim += "\n\nOrkestratörün ek talimatı: " + y["ek_talimat"]
        yeniden.append(Send("oku", {"ilan": ilanlar[k], "tur": d["okuma_turu"][k] + 1,
                                    "geribildirim": geribildirim}))
    if yeniden:
        return yeniden
    return [
        Send("ele", {"firma_id": f, "kimlik": k, "ozet": ozet})
        for f in d["firmalar"]
        for k, ozet in d.get("ozetler", {}).items()
    ] or [Send("sirala", d)]


def kurallari_uygula(eleme: dict) -> tuple[dict, str | None]:
    """Ön eleme talimatındaki kesin kurallar kodla zorlanır (soft guideline -> hard enforcement).
    LLM'in kararı kurala uymuyorsa düzeltilir ve neyin değiştiği döndürülür."""
    once = (eleme["puan"], eleme["karar"])
    eleme = dict(eleme)
    eleme["puan"] = max(0, min(100, eleme["puan"]))
    if eleme["is_alani_uyumu"] == "uyumsuz":
        eleme["puan"] = min(eleme["puan"], 15)
    eleme["karar"] = "incele" if eleme["puan"] >= 60 else "belki" if eleme["puan"] >= 30 else "uygun_degil"
    sonra = (eleme["puan"], eleme["karar"])
    return eleme, (None if once == sonra else f"{once[0]} {once[1]} -> {sonra[0]} {sonra[1]}")


def ele(p: dict) -> dict:
    """Bir firma ve bir ilan için Ön eleme agent'ı. Send ile paralel çağrılır."""
    firma_id, kimlik = p["firma_id"], p["kimlik"]
    yol = _ele_onbellek(firma_id, kimlik)
    try:
        if yol.exists():
            eleme = json.loads(yol.read_text(encoding="utf-8"))
        else:
            ozet = agentlar.IlanOzeti.model_validate(p["ozet"])
            eleme = agentlar.on_eleme(ozet, firma_yukle(firma_id)).model_dump()
            _yaz(yol, eleme)
    except llm.LLMHatasi as e:
        return {"hatalar": {f"{firma_id}|{kimlik}": str(e)}, "olaylar": [f"Ön eleme HATA {firma_id}/{kimlik}: {e}"]}
    eleme, duzeltme = kurallari_uygula(eleme)  # önbellekten gelen kararlara da uygulanır
    olaylar = [f"Ön eleme ({firma_id}): {eleme['puan']:>3} {eleme['karar']:12} {p['ozet']['konu'][:50]}"]
    if duzeltme:
        olaylar.append(f"Kural ({firma_id}/{kimlik}): LLM kararı kodla düzeltildi: {duzeltme}")
    return {"elemeler": {f"{firma_id}|{kimlik}": eleme}, "olaylar": olaylar}


def sirala(d: Durum) -> dict:
    ilanlar = {i["kimlik"]: i for i in d["ilanlar"]}
    listeler = {}
    for f in d["firmalar"]:
        satirlar = []
        for anahtar, eleme in d.get("elemeler", {}).items():
            firma_id, kimlik = anahtar.split("|", 1)
            if firma_id != f:
                continue
            ozet = d["ozetler"][kimlik]
            satirlar.append({
                "kimlik": kimlik,
                "puan": eleme["puan"],
                "karar": eleme["karar"],
                "konu": ozet["konu"],
                "idare": ozet["idare"],
                "il": ozet["il"],
                "ihale_tarihi": ozet["ihale_tarihi"],
                "gerekce": eleme["gerekce"],
                "eslesmeler": eleme["eslesmeler"],
                "kriterler": ozet["kriterler"],
                "dogrulanamayan_alintilar": d.get("dogrulama", {}).get(kimlik, []),
                "elestirmen_sorunlari": d.get("elestiri", {}).get(kimlik, []),
                "elestirmen_durumu": d.get("elestiri_durum", {}).get(kimlik, "atlandi"),
                "okuma_turu": d.get("okuma_turu", {}).get(kimlik, 1),
                "url": ilanlar[kimlik].get("url"),
            })
        listeler[f] = sorted(satirlar, key=lambda s: s["puan"], reverse=True)
    return {"listeler": listeler, "olaylar": ["Sıralama tamam."]}


def raporla(p: dict) -> dict:
    """Bir firma için Raporlayıcı agent'ı. Send ile firma başına paralel çağrılır."""
    firma_id, adaylar = p["firma_id"], p["adaylar"]
    if not adaylar:
        rapor = {"ozet": "Bu dönemde firmanın alanına uyan ihale bulunamadı.",
                 "oncelikli_ihaleler": [], "ortak_eksikler": [], "uyarilar": []}
        return {"raporlar": {firma_id: rapor}, "olaylar": [f"Raporlayıcı ({firma_id}): aday yok, LLM çağrılmadı."]}
    girdi = json.dumps([firma_id, adaylar, date.today().isoformat()], ensure_ascii=False, sort_keys=True)
    yol = SONUC / "rapor" / f"{firma_id}-{hashlib.sha1(girdi.encode()).hexdigest()[:12]}.json"
    try:
        if yol.exists():
            rapor = json.loads(yol.read_text(encoding="utf-8"))
        else:
            rapor = agentlar.raporla(firma_yukle(firma_id), adaylar, date.today().isoformat()).model_dump()
            _yaz(yol, rapor)
    except llm.LLMHatasi as e:
        return {"hatalar": {f"rapor|{firma_id}": str(e)}, "olaylar": [f"Raporlayıcı HATA {firma_id}: {e}"]}
    return {"raporlar": {firma_id: rapor},
            "olaylar": [f"Raporlayıcı ({firma_id}): {len(rapor['oncelikli_ihaleler'])} öncelikli ihale."]}


def rapora_dagit(d: Durum) -> list[Send]:
    return [
        Send("raporla", {"firma_id": f, "adaylar": [s for s in satirlar if s["karar"] != "uygun_degil"]})
        for f, satirlar in d["listeler"].items()
    ] or [Send("insan", d)]


def insan(d: Durum) -> dict:
    """İnsan onay noktası: sistem durur, kullanıcı ilgilendiği ihaleleri seçer."""
    secim = interrupt({"soru": "Hangi ihalelerle ilgileniyorsunuz?", "listeler": d["listeler"]})
    return {"secimler": secim or [], "olaylar": [f"Kullanıcı {len(secim or [])} ihale seçti."]}


# ---------------------------------------------------------------- graf

def grafik_kur():
    g = StateGraph(Durum)
    g.add_node("tara", tara)
    g.add_node("oku", oku)
    g.add_node("dogrula", dogrula)
    g.add_node("ele", ele)
    g.add_node("sirala", sirala)
    g.add_node("raporla", raporla)
    g.add_node("insan", insan)

    g.add_edge(START, "tara")
    g.add_conditional_edges(
        "tara",
        lambda d: [Send("oku", {"ilan": i, "tur": 1}) for i in d["ilanlar"]] or [Send("sirala", d)],
        ["oku", "sirala"],
    )
    g.add_edge("oku", "dogrula")
    g.add_node("elestir", elestir)
    g.add_node("orkestre", orkestre)
    g.add_conditional_edges("dogrula", elestire_dagit, ["elestir", "orkestre"])
    g.add_edge("elestir", "orkestre")
    g.add_conditional_edges("orkestre", dogrulama_sonrasi, ["oku", "ele", "sirala"])
    g.add_edge("ele", "sirala")
    g.add_conditional_edges("sirala", rapora_dagit, ["raporla", "insan"])
    g.add_edge("raporla", "insan")
    g.add_edge("insan", END)
    return g.compile(checkpointer=InMemorySaver())


PARALELLIK = 4  # aynı anda en fazla bu kadar LLM çağrısı