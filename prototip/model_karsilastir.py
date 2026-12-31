"""Aynı 27 ilanı farklı modellerle uçtan uca çalıştırır ve Opus 5.5 ile karşılaştırır.

Kullanım: LLM_BACKEND=api uv run model_karsilastir.py
Her yapılandırma veri/karsilastirma/<ad>/ altına kendi önbelleğini yazar; asıl önbelleğe dokunmaz.
Bitmiş bir yapılandırma (ozet.json var) yeniden çalıştırılmaz. Sonuç: veri/karsilastirma/tablo.md
"""

from __future__ import annotations

import json
import shutil
import time
import uuid
from pathlib import Path

import llm
import orkestrator

KOK = Path(__file__).parent / "veri" / "karsilastirma"
BITIS, GUN = "2026-12-11", 3

# $/1M token (girdi, çıktı); önbellek yazma 1.25x, okuma 0.1x girdi
FIYAT = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}

# ad, model, önceki yapılandırmadan alınacak okuma sonuçları (karma: okuma ve critic Opus, gerisi Haiku)
YAPILANDIRMALAR = [
    ("opus", "claude-opus-5-5", None),
    ("sonnet", "claude-sonnet-5-5", None),
    ("haiku", "claude-haiku-5-5", None),
    ("karma", "claude-haiku-5-5", "opus"),
]


def maliyet(kullanim: dict) -> float:
    toplam = 0.0
    for model, k in kullanim.items():
        g, c = FIYAT.get(model, FIYAT["claude-opus-5-5"])
        toplam += (k["girdi"] * g + k["onbellek_yazma"] * g * 1.25 + k["onbellek_okuma"] * g * 0.1
                   + k["cikti"] * c) / 1e6
    return toplam


def calistir(ad: str, model: str, onceki: str | None) -> dict:
    dizin = KOK / ad
    if (dizin / "ozet.json").exists():
        return json.loads((dizin / "ozet.json").read_text(encoding="utf-8"))
    shutil.rmtree(dizin, ignore_errors=True)
    if onceki:
        for alt in ("ozet", "elestiri"):
            shutil.copytree(KOK / onceki / alt, dizin / alt)
    orkestrator.SONUC = dizin
    llm.MODEL = model
    llm.KULLANIM.clear()
    graf = orkestrator.grafik_kur()
    ayar = {"configurable": {"thread_id": str(uuid.uuid4())}, "max_concurrency": orkestrator.PARALELLIK, "recursion_limit": orkestrator.RECURSION_LIMIT}
    bas = time.monotonic()
    for _ in graf.stream({"gun": GUN, "bitis": BITIS, "firmalar": orkestrator.firma_listesi()},
                         ayar, stream_mode="updates"):
        pass
    d = graf.get_state(ayar).values
    ozet = {
        "ad": ad, "model": model, "sure_sn": round(time.monotonic() - bas, 1),
        "kullanim": dict(llm.KULLANIM), "maliyet_usd": round(maliyet(llm.KULLANIM), 4),
        "hatalar": d.get("hatalar", {}),
        "ihale_mi": {k: o["teklif_alinan_ihale_mi"] for k, o in d.get("ozetler", {}).items()},
        "kriter_sayisi": sum(len(o["kriterler"]) for o in d.get("ozetler", {}).values()),
        "dogrulanamayan": sum(len(v) for v in d.get("dogrulama", {}).values()),
        "elestirmen_sorunu": sum(len(v) for v in d.get("elestiri", {}).values()),
        "yeniden_okunan": sum(t > 1 for t in d.get("okuma_turu", {}).values()),
        "kararlar": {f"{f}|{s['kimlik']}": s["karar"] for f, satir in d.get("listeler", {}).items() for s in satir},
    }
    dizin.mkdir(parents=True, exist_ok=True)
    (dizin / "ozet.json").write_text(json.dumps(ozet, ensure_ascii=False, indent=1), encoding="utf-8")
    return ozet


def tablo(sonuclar: list[dict]) -> str:
    taban = sonuclar[0]
    satirlar = ["| Yapılandırma | Süre | Maliyet | Hata | Kriter | Alıntı birebir | Critic itirazı | Yeniden okuma "
                "| İhale mi? uyumu | Ön eleme kararı uyumu | Aday (incele+belki) uyumu |",
                "|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in sonuclar:
        ortak = [k for k in taban["kararlar"] if k in s["kararlar"]]
        ayni = sum(taban["kararlar"][k] == s["kararlar"][k] for k in ortak)
        aday = sum((taban["kararlar"][k] != "uygun_degil") == (s["kararlar"][k] != "uygun_degil") for k in ortak)
        ihale = sum(taban["ihale_mi"].get(k) == v for k, v in s["ihale_mi"].items())
        kr = s["kriter_sayisi"]
        satirlar.append(
            f"| {s['ad']} ({s['model']}) | {s['sure_sn']:.0f} sn | ${s['maliyet_usd']:.2f} | {len(s['hatalar'])} "
            f"| {kr} | {kr - s['dogrulanamayan']}/{kr} | {s['elestirmen_sorunu']} | {s['yeniden_okunan']} "
            f"| {ihale}/{len(s['ihale_mi'])} | {ayni}/{len(ortak)} | {aday}/{len(ortak)} |")
    return "\n".join(satirlar)


if __name__ == "__main__":
    assert llm.BACKEND == "api", "LLM_BACKEND=api ile çalıştırın"
    sonuclar = []
    for ad, model, onceki in YAPILANDIRMALAR:
        print(f"{ad} ({model}) çalışıyor...", flush=True)
        s = calistir(ad, model, onceki)
        print(f"  {s['sure_sn']} sn, ${s['maliyet_usd']}, {len(s['hatalar'])} hata", flush=True)
        sonuclar.append(s)
    metin = tablo(sonuclar)
    (KOK / "tablo.md").write_text(metin + "\n", encoding="utf-8")
    print(metin)