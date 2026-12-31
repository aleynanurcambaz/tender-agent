"""Kritik yol ve slack ölçümü: grafı boş bir önbellekle bir kez çalıştırır ve her agent çağrısının
süresini kaydeder.

Kullanım: LLM_BACKEND=api uv run kritik_yol.py [--gun 3 --bitis 2026-12-11]
Maliyet: 27 ilan için yaklaşık 2 dolar. Asıl önbelleğe dokunmaz (veri/kritik_yol/ altına yazar).
Sonuç: veri/kritik_yol/sonuc.md

Send ile açılan dallar her aşamanın sonunda birbirini bekler. Bu yüzden:
- kritik yol (sınırsız paralellikte) = her aşamadaki EN YAVAŞ çağrının süreleri toplamı
- bir çağrının slack'i = o aşamanın en yavaş çağrısı - kendi süresi (boşta bekleme)
- gözlenen süre ayrıca max_concurrency sınırını da içerir
"""
from __future__ import annotations

import argparse
import statistics
import threading
import time
import uuid
from collections import Counter
from pathlib import Path

import agentlar
import kaynaklar
import llm
import orkestrator

KOK = Path(__file__).parent / "veri" / "kritik_yol"
kayit: list[tuple[str, float, float]] = []  # (aşama, başlangıç, bitiş)
_kilit = threading.Lock()
_elestiri_sayac: Counter = Counter()
BAS = time.monotonic()


def sar(fn, asama_bul):
    def sarili(*a, **k):
        asama = asama_bul(*a, **k)
        t0 = time.monotonic()
        try:
            return fn(*a, **k)
        finally:
            with _kilit:
                kayit.append((asama, t0 - BAS, time.monotonic() - BAS))
    return sarili


def elestir_asamasi(ozet, ilan, kontrol):
    with _kilit:
        _elestiri_sayac[ilan.kimlik] += 1
        return f"elestir (tur {_elestiri_sayac[ilan.kimlik]})"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--gun", type=int, default=3)
    p.add_argument("--bitis", default="2026-12-11")
    a = p.parse_args()
    assert llm.BACKEND == "api", "LLM_BACKEND=api ile çalıştırın"

    dizin = KOK / time.strftime("%Y%m%d-%H%M%S")
    orkestrator.SONUC = dizin  # boş önbellek: her çağrı gerçekten yapılır
    kaynaklar.topla = sar(kaynaklar.topla, lambda *x, **y: "tara")
    agentlar.ilan_oku = sar(agentlar.ilan_oku, lambda ilan, geribildirim=None: f"oku (tur {2 if geribildirim else 1})")
    agentlar.elestir = sar(agentlar.elestir, elestir_asamasi)
    agentlar.orkestre_et = sar(agentlar.orkestre_et, lambda *x: "orkestre")
    agentlar.on_eleme = sar(agentlar.on_eleme, lambda *x: "ele")
    agentlar.raporla = sar(agentlar.raporla, lambda *x: "raporla")

    graf = orkestrator.grafik_kur()
    ayar = {"configurable": {"thread_id": str(uuid.uuid4())},
            "max_concurrency": orkestrator.PARALELLIK, "recursion_limit": orkestrator.RECURSION_LIMIT}
    for _ in graf.stream({"gun": a.gun, "bitis": a.bitis, "firmalar": orkestrator.firma_listesi()},
                         ayar, stream_mode="updates"):
        pass
    toplam = time.monotonic() - BAS

    asamalar: dict[str, list[tuple[float, float]]] = {}
    for ad, b, s in kayit:
        asamalar.setdefault(ad, []).append((b, s))
    sirali = sorted(asamalar.items(), key=lambda kv: min(b for b, _ in kv[1]))

    satirlar = ["| Aşama | Çağrı | En hızlı | Ortalama | En yavaş (kritik yol) | Toplam slack | Gözlenen süre |",
                "|---|---|---|---|---|---|---|"]
    kritik = 0.0
    for ad, cagrilar in sirali:
        sureler = [s - b for b, s in cagrilar]
        enuzun = max(sureler)
        kritik += enuzun
        gozlenen = max(s for _, s in cagrilar) - min(b for b, _ in cagrilar)
        satirlar.append(f"| {ad} | {len(sureler)} | {min(sureler):.1f} sn | {statistics.mean(sureler):.1f} sn "
                        f"| {enuzun:.1f} sn | {sum(enuzun - x for x in sureler):.1f} sn | {gozlenen:.1f} sn |")
    tur2 = sum(max(s - b for b, s in c) for ad, c in sirali if "tur 2" in ad)
    metin = "\n".join(satirlar) + (
        f"\n\n- Gözlenen toplam süre: {toplam:.1f} sn (max_concurrency = {orkestrator.PARALELLIK})"
        f"\n- Kritik yol, sınırsız paralellikte: {kritik:.1f} sn"
        f"\n- Yeniden okuma turunun kritik yola eklediği: {tur2:.1f} sn"
        f"\n- Fark (gözlenen - kritik yol), eşzamanlılık sınırının bedeli: {toplam - kritik:.1f} sn\n")
    dizin.mkdir(parents=True, exist_ok=True)
    (KOK / "sonuc.md").write_text(metin, encoding="utf-8")
    print(metin)


if __name__ == "__main__":
    main()
