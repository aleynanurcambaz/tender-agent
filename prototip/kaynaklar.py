"""İlan kaynakları.

1. Resmi Gazete "Artırma, Eksiltme ve İhale İlânları" bölümü (otomatik, herkese açık).
2. ilanlar_elle/ klasörü: kullanıcının elle eklediği ilan metinleri (.txt, .md veya .pdf).

ilan.gov.tr API'si tarayıcı dışındaki istemcilere 403 döndürdüğü için kullanılmıyor
(11 Aralık 2026 denemesi). Tarayıcı taklidi yapılmaz.
"""

from __future__ import annotations

import io
import re
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader

KOK = Path(__file__).parent
ONBELLEK = KOK / "veri" / "ilanlar"
ELLE = KOK / "ilanlar_elle"

RG = "https://www.resmigazete.gov.tr"
USER_AGENT = "ihale-asistani-ogrenci-projesi/0.1 (egitim amacli prototip)"
BEKLEME_SN = 1.0  # sunucuyu yormamak için istekler arası bekleme


@dataclass
class Ilan:
    kimlik: str  # ör. rg-20261211-3-2
    kaynak: str  # "resmi_gazete" veya "elle"
    tarih: str  # yayın tarihi, GG.AA.YYYY
    baslik: str
    metin: str
    url: str | None = None


def _istemci() -> httpx.Client:
    return httpx.Client(timeout=60, follow_redirects=True, headers={"user-agent": USER_AGENT})


def _pdf_metni(veri: bytes) -> str:
    okuyucu = PdfReader(io.BytesIO(veri))
    return "\n".join((sayfa.extract_text() or "") for sayfa in okuyucu.pages).strip()


def _baslik(metin: str) -> str:
    for satir in metin.splitlines():
        satir = satir.strip()
        if re.match(r"^\d{1,2}[./]\d{1,2}[./]\d{4}", satir):  # RG sayfa üstbilgisi
            continue
        if len(satir) > 8:
            return satir[:140]
    return "(başlıksız)"


def _ihale_bolumu_sayfasi(c: httpx.Client, gun: date) -> str | None:
    """O günün ilan bölümleri içinden 'İhale İlânları' sayfasının adresini bulur."""
    yol = f"{RG}/ilanlar/eskiilanlar/{gun:%Y}/{gun:%m}/{gun:%Y%m%d}"
    for no in range(2, 8):
        url = f"{yol}-{no}.htm"
        r = c.get(url)
        time.sleep(BEKLEME_SN)
        if r.status_code != 200:
            continue
        metin = BeautifulSoup(r.content, "html.parser").get_text(" ").upper()
        if "İHALE İL" in metin and "ARTIRMA" in metin:
            return url
    return None


def resmi_gazete(gun: date, c: httpx.Client) -> list[Ilan]:
    """Bir günün Resmi Gazete ihale ilanlarını indirir; diskte önbellekler."""
    klasor = ONBELLEK / f"rg-{gun:%Y%m%d}"
    if klasor.exists():
        return _klasorden_oku(klasor, gun)

    sayfa = _ihale_bolumu_sayfasi(c, gun)
    if sayfa is None:
        klasor.mkdir(parents=True, exist_ok=True)  # o gün ilan yok; tekrar sorma
        return []

    r = c.get(sayfa)
    pdfler = sorted(
        set(re.findall(r'href="([^"]+?\.pdf)"', r.text)),
        key=lambda a: int(re.search(r"-(\d+)\.pdf$", a).group(1)) if re.search(r"-(\d+)\.pdf$", a) else 0,
    )
    klasor.mkdir(parents=True, exist_ok=True)
    taban = sayfa.rsplit("/", 1)[0]
    for ad in pdfler:
        url = ad if ad.startswith("http") else f"{taban}/{ad}"
        time.sleep(BEKLEME_SN)
        pr = c.get(url)
        if pr.status_code != 200:
            continue
        try:
            metin = _pdf_metni(pr.content)
        except Exception:
            continue
        stem = Path(ad).stem  # 20261211-3-2
        (klasor / f"{stem}.txt").write_text(f"URL: {url}\n\n{metin}", encoding="utf-8")
    return _klasorden_oku(klasor, gun)


def _klasorden_oku(klasor: Path, gun: date) -> list[Ilan]:
    ilanlar = []
    for dosya in sorted(klasor.glob("*.txt")):
        icerik = dosya.read_text(encoding="utf-8")
        url = None
        if icerik.startswith("URL: "):
            ilk, _, icerik = icerik.partition("\n\n")
            url = ilk[5:].strip()
        if len(icerik) < 200:  # boş veya görsel PDF
            continue
        ilanlar.append(
            Ilan(
                kimlik=f"rg-{dosya.stem}",
                kaynak="resmi_gazete",
                tarih=f"{gun:%d.%m.%Y}",
                baslik=_baslik(icerik),
                metin=icerik,
                url=url,
            )
        )
    return ilanlar


def elle_eklenenler() -> list[Ilan]:
    ilanlar = []
    for dosya in sorted(ELLE.glob("*")):
        if dosya.suffix.lower() in {".txt", ".md"}:
            metin = dosya.read_text(encoding="utf-8")
        elif dosya.suffix.lower() == ".pdf":
            metin = _pdf_metni(dosya.read_bytes())
        else:
            continue
        if len(metin.strip()) < 100:
            continue
        ilanlar.append(
            Ilan(
                kimlik=f"elle-{dosya.stem}",
                kaynak="elle",
                tarih="",
                baslik=_baslik(metin),
                metin=metin,
            )
        )
    return ilanlar


def topla(gun_sayisi: int, bitis: date | None = None, elle: bool = True) -> list[Ilan]:
    bitis = bitis or date.today()
    ilanlar: list[Ilan] = []
    with _istemci() as c:
        for i in range(gun_sayisi):
            ilanlar.extend(resmi_gazete(bitis - timedelta(days=i), c))
    if elle:
        ilanlar.extend(elle_eklenenler())
    return ilanlar
