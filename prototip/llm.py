"""LLM çağrı katmanı: tek fonksiyon, iki arka uç.

LLM_BACKEND=claude-cli (varsayılan): yerel `claude -p` komutu, Claude Code'a giriş
    yapılmış hesabı (Pro/Max üyelik) kullanır. Yalnızca ekibin kendi az sayıdaki
    denemeleri içindir; başkalarına sunulan bir servis bu yolla çalıştırılamaz.
LLM_BACKEND=api: Anthropic API (ANTHROPIC_API_KEY ya da `ant auth login`).
    Ölçüm ve demo için bu kullanılmalı.

Her iki arka uç da yapılandırılmış çıktı döndürür: verilen Pydantic modeline göre
doğrulanmış bir nesne.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
from typing import TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

BACKEND = os.environ.get("LLM_BACKEND", "claude-cli")
MODEL = os.environ.get("LLM_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("LLM_EFFORT", "low")  # ilan okuma basit bir çıkarım işi


class LLMHatasi(RuntimeError):
    pass


# API arka ucunda model başına token sayacı (maliyet ölçümü için). Paralel dallar aynı anda yazar.
KULLANIM: dict[str, dict[str, int]] = {}
_kilit = threading.Lock()


def _kaydet(yanit) -> None:
    u = yanit.usage
    with _kilit:
        k = KULLANIM.setdefault(yanit.model, {"istek": 0, "girdi": 0, "cikti": 0,
                                              "onbellek_yazma": 0, "onbellek_okuma": 0})
        k["istek"] += 1
        k["girdi"] += u.input_tokens or 0
        k["cikti"] += u.output_tokens or 0
        k["onbellek_yazma"] += getattr(u, "cache_creation_input_tokens", 0) or 0
        k["onbellek_okuma"] += getattr(u, "cache_read_input_tokens", 0) or 0


def _sema(model: type[BaseModel]) -> dict:
    """Pydantic şemasını yapılandırılmış çıktıya uygun hale getirir."""
    sema = model.model_json_schema()

    def duzelt(dugum):
        if isinstance(dugum, dict):
            if dugum.get("type") == "object":
                dugum["additionalProperties"] = False
                dugum["required"] = list(dugum.get("properties", {}).keys())
            dugum.pop("title", None)
            dugum.pop("default", None)
            for deger in dugum.values():
                duzelt(deger)
        elif isinstance(dugum, list):
            for deger in dugum:
                duzelt(deger)

    duzelt(sema)
    return sema


DENEME = 2  # geçici ya da biçim hatasında en fazla bu kadar deneme


def yapilandirilmis(sistem: str, kullanici: str, cikti: type[T]) -> T:
    """Yapılandırılmış LLM çağrısı. Her hata LLMHatasi olarak döner, böylece düğümler
    yakalayıp akışı sürdürebilir; tek bir öğenin hatası bütün grafı düşürmez.

    Yeniden deneme yalnız geçici ya da biçim hatalarında yapılır (zaman aşımı, bozuk JSON,
    şemaya uymayan çıktı). Reddetme ve max_tokens kalıcıdır, yeniden denenmez. API arka
    ucunda 429/5xx gibi ağ hatalarını Anthropic SDK'sı kendisi yeniden dener. Çağrılar
    dışarıya etki bırakmaz ve önbellek ancak başarılı yanıttan sonra yazılır; bu yüzden
    yeniden denemek idempotenttir.
    """
    if BACKEND not in ("api", "claude-cli"):
        raise LLMHatasi(f"Bilinmeyen LLM_BACKEND: {BACKEND}. 'api' ya da 'claude-cli' kullanın.")
    cagri = _api if BACKEND == "api" else _claude_cli
    son: Exception | None = None
    for _ in range(DENEME):
        try:
            return cagri(sistem, kullanici, cikti)
        except (subprocess.TimeoutExpired, json.JSONDecodeError, ValidationError) as e:
            son = e
    raise LLMHatasi(f"{DENEME} denemede geçerli yanıt alınamadı ({type(son).__name__}); "
                    f"bu öğe atlandı ve raporda HATA olarak görünür. Ayrıntı: {str(son)[:200]}")


def _api(sistem: str, kullanici: str, cikti: type[T]) -> T:
    import anthropic

    client = anthropic.Anthropic()
    try:
        yanit = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=sistem,
            messages=[{"role": "user", "content": kullanici}],
            thinking={"type": "adaptive"},
            output_config={
                "effort": EFFORT,
                "format": {"type": "json_schema", "schema": _sema(cikti)},
            },
            # Güvenlik sınıflandırıcısı reddederse istek sunucu tarafında başka modelle tekrarlanır.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.APIError as e:  # 429/5xx'i SDK zaten yeniden denedi; burası kalıcı hata
        raise LLMHatasi(f"API hatası ({type(e).__name__}): {str(e)[:200]}. "
                        "Anahtarı ve bakiyeyi kontrol edin; öğe raporda HATA olarak görünür.") from e
    _kaydet(yanit)
    if yanit.stop_reason == "refusal":
        raise LLMHatasi("Model isteği reddetti (refusal).")
    if yanit.stop_reason == "max_tokens":
        raise LLMHatasi("Yanıt max_tokens sınırında kesildi.")
    metin = "".join(b.text for b in yanit.content if b.type == "text")
    return cikti.model_validate_json(metin)

def _claude_cli(sistem: str, kullanici: str, cikti: type[T]) -> T:
    komut = [
        "claude",
        "-p",
        "--output-format", "json",
        "--json-schema", json.dumps(_sema(cikti), ensure_ascii=False),
        "--model", MODEL,
        "--system-prompt", sistem,
        "--tools", "",
        "--no-session-persistence",
    ]
    ortam = dict(os.environ)
    # API anahtarı tanımlıysa `claude -p` onu kullanır; bu arka uçta üyelik kullanılsın.
    ortam.pop("ANTHROPIC_API_KEY", None)
    with tempfile.TemporaryDirectory() as bos:  # proje CLAUDE.md'si yüklenmesin
        sonuc = subprocess.run(
            komut, input=kullanici, capture_output=True, text=True,
            cwd=bos, env=ortam, timeout=600,
        )
    if sonuc.returncode != 0:
        raise LLMHatasi(f"claude -p hata verdi: {sonuc.stderr.strip()[:500] or sonuc.stdout[:500]}")
    veri = json.loads(sonuc.stdout)
    if veri.get("is_error"):
        raise LLMHatasi(f"claude -p hata: {str(veri.get('result'))[:500]}")
    yapi = veri.get("structured_output")
    if yapi is None:
        raise LLMHatasi("claude -p yapılandırılmış çıktı döndürmedi.")
    return cikti.model_validate(yapi)