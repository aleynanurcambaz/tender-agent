"""PreToolUse hook: projenin etik ve güvenlik kurallarını kodla zorlar.

Engellenen (exit 2, neden stderr'e yazılır ve Claude'a geri gider):
- EKAP ve ilan.gov.tr'ye her türlü otomatik istek (WebFetch, curl, httpx, requests ...)
- .env dosyalarının okunması, yazılması ya da aranması
Kurallar README'de de yazılı (soft guideline); bu script onları atlanamaz hale getirir (hard enforcement).
"""
import json
import re
import sys

YASAK_ALAN = re.compile(r"(ekap\.kik\.gov\.tr|ekapv2\.kik\.gov\.tr|ekap\.gov\.tr|ilan\.gov\.tr)", re.I)
ENV_DOSYA = re.compile(r"(^|[\\/\s\"'=])\.env(\.[\w-]+)?($|[\s\"';|&>])", re.I)


def engelle(neden: str, yerine: str) -> None:
    print(f"ENGELLENDİ: {neden}\nBunun yerine: {yerine}", file=sys.stderr)
    sys.exit(2)


def main() -> None:
    try:
        veri = json.load(sys.stdin)
    except json.JSONDecodeError:
        sys.exit(0)  # beklenmeyen girdi: karışma
    arac, girdi = veri.get("tool_name", ""), veri.get("tool_input", {}) or {}
    metin = json.dumps(girdi, ensure_ascii=False)

    if YASAK_ALAN.search(metin):
        engelle("EKAP ve ilan.gov.tr'ye otomatik istek gönderilmez (bot koruması, kota, kullanım koşulları).",
                "Resmi Gazete ilanlarını kullanın ya da ilan metnini elle prototip/ilanlar_elle/ klasörüne koyun.")
    hedef = " ".join(str(girdi.get(k, "")) for k in ("file_path", "path", "pattern", "command"))
    if arac in ("Read", "Edit", "Write", "Grep", "Glob", "Bash") and ENV_DOSYA.search(hedef.replace(".env.example", "")):
        engelle(".env dosyası API anahtarı içerir; okunamaz, yazılamaz, aranamaz.",
                "Gereken değişken adlarını README'deki 'LLM arka ucu' tablosundan alın; değerleri kullanıcı kendisi girer.")
    sys.exit(0)


if __name__ == "__main__":
    main()
