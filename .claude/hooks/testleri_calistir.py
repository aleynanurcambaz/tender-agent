"""Stop hook: kalite kapısı. Testler geçmeden Claude işi bitirdi sayılmaz.

Testler kırılırsa exit 2 ile durması engellenir ve hata çıktısı Claude'a geri gider.
stop_hook_active true ise (zaten bir kez geri gönderildiyse) sonsuz döngüye girmemek için durmasına izin verilir.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

try:
    veri = json.load(sys.stdin)
except json.JSONDecodeError:
    veri = {}
if veri.get("stop_hook_active"):
    sys.exit(0)

kok = Path(os.environ.get("CLAUDE_PROJECT_DIR", Path(__file__).resolve().parents[2])) / "prototip"
uv = shutil.which("uv")
komut = [uv] if uv else [sys.executable, "-m", "uv"]
sonuc = subprocess.run(komut + ["run", "python", "test_orkestre.py"], cwd=kok,
                       capture_output=True, text=True, timeout=280)
if sonuc.returncode != 0:
    print("Testler geçmedi; işi bitirmeden önce düzeltin.\n" + (sonuc.stderr or sonuc.stdout)[-2000:], file=sys.stderr)
    sys.exit(2)
sys.exit(0)
