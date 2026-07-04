# H1 a H3 measurement-only vystupy

Tento adresar obsahuje odvozene vystupy pro H1 `/ping` a H3 `/compute`.
Puvodni CSV soubory zustaly beze zmeny.

Vygenerovano skriptem:

- `nastroje/prepare_h1_h3_measurement_only.py`

Vystupy pro H1:

- `h1_manifest_zdroju.csv` - auditni manifest H1 ostrych exportu.
- `h1_pokryti_behu.csv` - kontrola pokryti ostrych H1 behu.
- `h1_anova_measurement_only.csv` - finalni H1 tabulka pro ANOVA, jeden radek = jeden ostry beh.

Vystupy pro H3 compute:

- `h3_compute_manifest_zdroju.csv` - auditni manifest H3 compute ostrych exportu.
- `h3_compute_pokryti_behu.csv` - kontrola pokryti ostrych H3 compute behu.
- `h3_compute_anova_measurement_only.csv` - finalni H3 compute tabulka pro ANOVA, jeden radek = jeden ostry beh.

Pouzite pravidlo:

- Warmup 60 s a cooldown 60 s se nezahrnuji.
- Measurement faze ma delku 180 s.
- Protoze H1/H3 exporty nemaji u vsech behu kumulativni `req_count`, measurement cast je odvozena z plateau v `RPS by runtime`, tedy ze stabilni casti po nabehu a pred dobehem.
- V techto Grafana/Prometheus exportech to odpovida `8` stabilnim 15s bodum.
- `rps_mean` je prumer RPS v tomto plateau.
- `p99_latency_ms` je maximum P99 latency v tomto plateau; `p99_latency_ms_mean` je uveden jako doplnkova citlivostni metrika.
- `http_error_rate_pct` je maximum error rate v tomto plateau.
- CPU/RAM metriky jsou orezane na stejny measurement interval.

Pokryti:

- H1 ma kompletni hlavni metriky pro `27/27` ostrych behu.
- H3 compute ma kompletni hlavni metriky pro `27/27` ostrych behu.

Poznamky:

- U nekterych stabilnich behu nejsou uvnitr measurement okna zadne vzorky `Dropped iterations_s`; to nebrani ANOVA pro hlavni metriky.
- U H3 byly nektere soubory `4.csv` namapovany podle slozky, jednotek a chybejici metriky v danem behu.
