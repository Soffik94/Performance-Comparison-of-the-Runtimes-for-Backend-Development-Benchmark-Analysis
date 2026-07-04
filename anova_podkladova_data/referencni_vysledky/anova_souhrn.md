# ANOVA vysledky pro overeni hypotez

Vstupem jsou measurement-only tabulky. Jeden radek odpovida jednomu ostremu behu.
Pouzity model: dvoufaktorova ANOVA `runtime * target_rps`.
Post-hoc porovnani runtime jsou parove t-testy v ramci kazde hladiny zateze s Bonferroni korekci.

## H1 / ping

### rps_mean
- runtime effect: p=<0.0001, partial eta^2=0.9993
- interaction runtime*target_rps: p=<0.0001
- 4000 RPS: best `bun`; means bun=4000, deno=4000, node=4000
- 5900 RPS: best `node`; means bun=5892, deno=5893, node=5894
- 9000 RPS: best `bun`; means bun=8842, deno=8825, node=5997

### p99_latency_ms
- runtime effect: p=<0.0001, partial eta^2=0.9871
- interaction runtime*target_rps: p=<0.0001
- 4000 RPS: best `bun`; means bun=1.13, deno=1.263, node=7.363
- 5900 RPS: best `bun`; means bun=5.203, deno=5.74, node=15.7
- 9000 RPS: best `bun`; means bun=46.2, deno=49.83, node=259.3

## H2 / databaze

### read
- db_p99_latency_ms: runtime p=<0.0001, partial eta^2=0.9949, interaction p=<0.0001
- 1000 RPS: best `bun`; means bun=1.773, deno=1.793, node=3.32
- 2000 RPS: best `deno`; means bun=1.507, deno=1.467, node=7.713
- 3000 RPS: best `bun`; means bun=1.427, deno=1.553, node=15.4
- db_ttfb_p99_ms: runtime p=<0.0001, partial eta^2=0.9946, interaction p=<0.0001
- 1000 RPS: best `deno`; means bun=1.697, deno=1.687, node=3.23
- 2000 RPS: best `deno`; means bun=1.443, deno=1.407, node=7.637
- 3000 RPS: best `bun`; means bun=1.333, deno=1.383, node=15.37
- average_io_rps: runtime p=0.8867, partial eta^2=0.01327, interaction p=0.4201
- 1000 RPS: best `node`; means bun=999.7, deno=999.6, node=999.7
- 2000 RPS: best `bun`; means bun=2000, deno=1999, node=1999
- 3000 RPS: best `deno`; means bun=2999, deno=2999, node=2999

### write
- db_p99_latency_ms: runtime p=0.2058, partial eta^2=0.1611, interaction p=0.2910
- 1000 RPS: best `bun`; means bun=2.007, deno=2.463, node=3.257
- 2000 RPS: best `bun`; means bun=1.607, deno=1.96, node=11.97
- 3000 RPS: best `bun`; means bun=1.937, deno=2.403, node=132.6
- db_ttfb_p99_ms: runtime p=0.2052, partial eta^2=0.1614, interaction p=0.2889
- 1000 RPS: best `bun`; means bun=1.903, deno=2.33, node=3.143
- 2000 RPS: best `bun`; means bun=1.543, deno=1.887, node=11.77
- 3000 RPS: best `bun`; means bun=1.747, deno=2.017, node=132.2
- average_io_rps: runtime p=0.3203, partial eta^2=0.1188, interaction p=0.5258
- 1000 RPS: best `bun`; means bun=999.7, deno=999.6, node=999.6
- 2000 RPS: best `bun`; means bun=1999, deno=1999, node=1999
- 3000 RPS: best `bun`; means bun=2999, deno=2999, node=2995

## H3

Primarni H3 pouziva `/ping`, tedy stejne vstupy jako H1, hlavne `p99_latency_ms`.

### primary ping
- p99_latency_ms: runtime p=<0.0001, partial eta^2=0.9871, interaction p=<0.0001
- 4000 RPS: best `bun`; means bun=1.13, deno=1.263, node=7.363
- 5900 RPS: best `bun`; means bun=5.203, deno=5.74, node=15.7
- 9000 RPS: best `bun`; means bun=46.2, deno=49.83, node=259.3
- rps_mean: runtime p=<0.0001, partial eta^2=0.9993, interaction p=<0.0001
- 4000 RPS: best `bun`; means bun=4000, deno=4000, node=4000
- 5900 RPS: best `node`; means bun=5892, deno=5893, node=5894
- 9000 RPS: best `bun`; means bun=8842, deno=8825, node=5997

### compute supplement
- p99_latency_ms: runtime p=<0.0001, partial eta^2=0.9834, interaction p=<0.0001
- 4000 RPS: best `deno`; means bun=0.7427, deno=0.713, node=5.803
- 6000 RPS: best `bun`; means bun=2.333, deno=2.623, node=9.773
- 8000 RPS: best `deno`; means bun=6.98, deno=6.97, node=27.7
- rps_mean: runtime p=<0.0001, partial eta^2=0.7525, interaction p=<0.0001
- 4000 RPS: best `bun`; means bun=4000, deno=4000, node=4000
- 6000 RPS: best `bun`; means bun=5999, deno=5998, node=5993
- 8000 RPS: best `bun`; means bun=7989, deno=7987, node=7968

## Poznamky k interpretaci

- Pocet opakovani je n=3 na bunku, proto je vhodne interpretovat hlavne velke efekty a konzistentni smer rozdilu.
- Pokud je interakce `runtime*target_rps` signifikantni, je dulezite cist rozdily hlavne po jednotlivych hladinach zateze.
- `anova_posthoc_runtime_pairs.csv` ukazuje, ktere runtime dvojice se lisi v ramci konkretni zateze.

## Varovani

- H3_compute_supplement / ram_used_mib_mean: Unbalanced cells for H3_compute_supplement ram_used_mib_mean: {('node', 4000): 3, ('node', 6000): 3, ('node', 8000): 3, ('deno', 4000): 3, ('deno', 6000): 2, ('deno', 8000): 3, ('bun', 4000): 3, ('bun', 6000): 3, ('bun', 8000): 3}
