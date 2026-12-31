"""Komut satırından orkestratörü çalıştırır.

Kullanım:
    uv run calistir.py                         # son 3 gün, tüm firmalar
    uv run calistir.py --gun 7 --firma bilisim --firma insaat
    uv run calistir.py --bitis 2026-12-11 --limit 5
    uv run calistir.py --sadece-tara           # LLM çağırmadan yalnızca ilanları listele
    uv run calistir.py --secimsiz              # insan seçimi adımında bekleme (toplu çalıştırma)

Sonuçlar veri/sonuclar/ altına önbelleklenir; aynı ilan ikinci kez LLM'e gönderilmez.
"""

from __future__ import annotations

import argparse
import uuid
from datetime import date

from langgraph.types import Command
from rich.console import Console
from rich.table import Table

import kaynaklar
import llm
import orkestrator

konsol = Console()
RENK = {"incele": "green", "belki": "yellow", "uygun_degil": "dim"}


def tablo(firma_id: str, satirlar: list[dict]) -> Table:
    firma = orkestrator.firma_yukle(firma_id)
    t = Table(title=f"{firma['unvan']}", show_lines=False, title_justify="left")
    for b in ("No", "Puan", "Karar", "Konu", "İdare", "İhale tarihi"):
        t.add_column(b)
    for n, s in enumerate(satirlar, 1):
        r = RENK[s["karar"]]
        uyari = " [red](doğrulanamadı)[/]" if s["dogrulanamayan_alintilar"] else ""
        t.add_row(str(n), f"[{r}]{s['puan']}[/]", f"[{r}]{s['karar']}[/]", s["konu"][:60] + uyari,
                  (s["idare"] or "")[:40], s["ihale_tarihi"] or "-")
    return t


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--gun", type=int, default=3)
    p.add_argument("--bitis", default=None, help="YYYY-AA-GG, varsayılan bugün")
    p.add_argument("--limit", type=int, default=None, help="en fazla bu kadar ilanı işle")
    p.add_argument("--firma", action="append", help="firmalar/ altındaki dosya adı; birden çok verilebilir")
    p.add_argument("--sadece-tara", action="store_true")
    p.add_argument("--secimsiz", action="store_true")
    a = p.parse_args()

    if a.sadece_tara:
        ilanlar = kaynaklar.topla(a.gun, date.fromisoformat(a.bitis) if a.bitis else None)
        for i in ilanlar:
            konsol.print(f"{i.kimlik:22} {i.baslik[:100]}")
        konsol.print(f"[bold]{len(ilanlar)}[/] ilan.")
        return

    firmalar = a.firma or orkestrator.firma_listesi()
    graf = orkestrator.grafik_kur()
    ayar = {"configurable": {"thread_id": str(uuid.uuid4())}, "max_concurrency": orkestrator.PARALELLIK, "recursion_limit": orkestrator.RECURSION_LIMIT}
    girdi = {"gun": a.gun, "bitis": a.bitis, "limit": a.limit, "firmalar": firmalar}
    konsol.print(f"LLM: {llm.BACKEND}, model {llm.MODEL}, effort {llm.EFFORT}. Firmalar: {', '.join(firmalar)}")

    for parca in graf.stream(girdi, ayar, stream_mode="updates"):
        for dugum, guncelleme in parca.items():
            if dugum == "__interrupt__":
                continue
            for olay in (guncelleme or {}).get("olaylar", []):
                konsol.print(f"[cyan]{dugum:8}[/] {olay}")

    durum = graf.get_state(ayar)
    listeler = durum.values.get("listeler", {})
    for f in firmalar:
        konsol.print(tablo(f, listeler.get(f, [])))

    for f, rapor in (durum.values.get("raporlar") or {}).items():
        konsol.rule(f"Raporlayıcı: {f}")
        konsol.print(rapor["ozet"])
        for n, o in enumerate(rapor["oncelikli_ihaleler"], 1):
            konsol.print(f"  {n}. [bold]{o['kimlik']}[/] {o['neden']}\n     -> {o['sonraki_adim']}")
        for u in rapor["uyarilar"]:
            konsol.print(f"  [yellow]! {u}[/]")

    if not durum.next:  # insan düğümüne gelinmedi
        return
    secim: list[str] = []
    if not a.secimsiz:
        for f in firmalar:
            satirlar = listeler.get(f, [])
            if not satirlar:
                continue
            cevap = konsol.input(f"[bold]{f}[/] için ilgilendiğiniz ilan numaraları (ör. 1,3; boş = hiçbiri): ")
            for parca in cevap.replace(" ", "").split(","):
                if parca.isdigit() and 1 <= int(parca) <= len(satirlar):
                    secim.append(f"{f}|{satirlar[int(parca) - 1]['kimlik']}")
    for parca in graf.stream(Command(resume=secim), ayar, stream_mode="updates"):
        for dugum, guncelleme in parca.items():
            for olay in (guncelleme or {}).get("olaylar", []):
                konsol.print(f"[cyan]{dugum:8}[/] {olay}")
    for s in secim:
        konsol.print(f"  ✓ {s}  [dim](sonraki adım: şartnameyi yükleyin)[/]")


if __name__ == "__main__":
    main()