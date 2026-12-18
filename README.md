# TipRanks scores

`scores.json` hər gün Bakı vaxtı ilə təxminən 09:41-də GitHub Actions tərəfindən yenilənir
(GitHub cron bəzən 5–30 dəqiqə gecikir). Bu, `.github/workflows/update.yml` faylında qurulub.

Tətbiqdən oxumaq üçün:

    https://raw.githubusercontent.com/<istifadəçi>/<repo>/main/scores.json

Format: `s` Smart Score; `t`/`tl`/`th` orta/ən aşağı/ən yuxarı 12 aylıq hədəf;
`cash`/`debt`/`cap` milyard dollarla; `p` son bağlanış qiyməti; `lo`/`hi` 52 həftəlik
min/maks; `d` qiymətin tarixi; `f` səhifənin oxunma tarixi.
Səhifədə olmayan rəqəm üçün açar yazılmır.
Səhifə oxunmayanda həmin səhmin köhnə qeydi qalır; bunu köhnə `f` tarixindən tanımaq olar.

Səhm siyahısı `scrape.py` faylının əvvəlindəki `TICKERS` siyahısındadır.
