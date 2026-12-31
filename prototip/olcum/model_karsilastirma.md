# Model karşılaştırması (16 Aralık 2026)

Resmi Gazete, 9-11 Aralık 2026: 27 ilan, 3 uydurma firma. Her yapılandırma boş önbellekle uçtan uca çalıştı (en fazla 4 paralel çağrı, effort low).
"Uyum" sütunları doğruluk değil, Opus 5.5 ile benzerliktir; doğruluk için olcum/etiketler.csv doldurulmalı.
Karma: okuma ve eleştirmen Opus 5.5 sonuçları kopyalandı; süre ve maliyet yalnız Haiku ile yapılan ön eleme ve brifingi içerir.

| Yapılandırma | Süre | Maliyet | Hata | Kriter | Alıntı birebir | Critic itirazı | Yeniden okuma | İhale mi? uyumu | Ön eleme kararı uyumu | Aday (incele+belki) uyumu |
|---|---|---|---|---|---|---|---|---|---|---|
| opus (claude-opus-5-5) | 139 sn | $2.19 | 0 | 223 | 223/223 | 0 | 0 | 27/27 | 81/81 | 81/81 |
| sonnet (claude-sonnet-5-5) | 120 sn | $1.12 | 0 | 158 | 157/158 | 0 | 3 | 27/27 | 80/81 | 81/81 |
| haiku (claude-haiku-5-5) | 86 sn | $0.06 | 0 | 114 | 107/114 | 10 | 3 | 26/27 | 77/81 | 78/81 |
| karma (claude-haiku-5-5) | 46 sn | $0.03 | 0 | 223 | 223/223 | 0 | 0 | 27/27 | 78/81 | 79/81 |
