"""Ön elemenin ölçümü.

1) Etiket dosyası üret (LLM çağırmaz):
       uv run olcum.py etiket-dosyasi --gun 14
   olcum/etiketler.csv oluşur. Her satır bir (firma, ilan) çifti. Ekip "uygun" sütununa
   e (bu firma bu ilana bakmalı) ya da h (bakmamalı) yazar. Etiketlerken sistemin
   kararına bakmayın; ilanın aslını (url) ve firmalar/*.json profilini okuyun.

2) Ölç (önce aynı ilanlar için calistir.py ya da arayüz çalıştırılmış olmalı):
       uv run olcum.py hesapla
   Pozitif tahmin iki eşikle raporlanır: yalnız "incele", ve "incele + belki".
"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import date
from pathlib import Path

import kaynaklar
import orkestrator

KOK = Path(__file__).parent
DOSYA = KOK / "olcum" / "etiketler.csv"
ALANLAR = ["firma", "kimlik", "tarih", "baslik", "url", "uygun", "not"]


def etiket_dosyasi(gun: int, bitis: str | None) -> None:
    ilanlar = kaynaklar.topla(gun, date.fromisoformat(bitis) if bitis else None)
    mevcut = {}
    if DOSYA.exists():  # var olan etiketleri koru
        with DOSYA.open(encoding="utf-8") as f:
            mevcut = {(r["firma"], r["kimlik"]): r for r in csv.DictReader(f)}
    DOSYA.parent.mkdir(parents=True, exist_ok=True)
    with DOSYA.open("w", encoding="utf-8", newline="") as f:
        y = csv.DictWriter(f, ALANLAR)
        y.writeheader()
        for firma in orkestrator.firma_listesi():
            for i in ilanlar:
                eski = mevcut.get((firma, i.kimlik), {})
                y.writerow({"firma": firma, "kimlik": i.kimlik, "tarih": i.tarih, "baslik": i.baslik,
                            "url": i.url or "", "uygun": eski.get("uygun", ""), "not": eski.get("not", "")})
    print(f"{DOSYA} yazıldı: {len(ilanlar)} ilan x {len(orkestrator.firma_listesi())} firma.")


def hesapla() -> None:
    with DOSYA.open(encoding="utf-8") as f:
        satirlar = [r for r in csv.DictReader(f) if r["uygun"].strip().lower() in {"e", "h"}]
    eksik_tahmin = 0
    ciftler = []
    for r in satirlar:
        yol = orkestrator._ele_onbellek(r["firma"], r["kimlik"])
        if not yol.exists():
            eksik_tahmin += 1
            continue
        ciftler.append((r["uygun"].strip().lower() == "e", json.loads(yol.read_text(encoding="utf-8"))["karar"]))
    print(f"Etiketli çift: {len(satirlar)}, sistem tahmini olan: {len(ciftler)}, tahmini eksik: {eksik_tahmin}")
    if not ciftler:
        return
    print(f"Gerçek pozitif (etiket 'e'): {sum(g for g, _ in ciftler)}")
    for ad, pozitif in [("yalnız 'incele'", {"incele"}), ("'incele' + 'belki'", {"incele", "belki"})]:
        tp = sum(g and k in pozitif for g, k in ciftler)
        fp = sum((not g) and k in pozitif for g, k in ciftler)
        fn = sum(g and k not in pozitif for g, k in ciftler)
        tn = len(ciftler) - tp - fp - fn
        p = tp / (tp + fp) if tp + fp else float("nan")
        r = tp / (tp + fn) if tp + fn else float("nan")
        print(f"\nEşik {ad}: TP={tp} FP={fp} FN={fn} TN={tn}")
        print(f"  precision = {p:.2f}   recall = {r:.2f}   doğruluk = {(tp + tn) / len(ciftler):.2f}")
    print("\nNot: recall daha önemli; kaçırılan uygun ihale, fazladan bakılan ilandan pahalıdır.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    alt = p.add_subparsers(dest="komut", required=True)
    e = alt.add_parser("etiket-dosyasi")
    e.add_argument("--gun", type=int, default=14)
    e.add_argument("--bitis", default=None)
    alt.add_parser("hesapla")
    a = p.parse_args()
    etiket_dosyasi(a.gun, a.bitis) if a.komut == "etiket-dosyasi" else hesapla()
