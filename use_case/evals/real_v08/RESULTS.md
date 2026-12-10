# TC8 results: replace the closed model, keep the numbers

Reports for every run (ids, labels, structured outputs; no ticket text) are in the sibling directories. Regenerate this table with no model calls:

```
python3 use_case/evals/tc8/summarize.py <private results dir> --copy-to use_case/evals/real_v08/results
```

`right` is `status_accuracy` out of the split size, `over` is over-grants (`no_over_privilege`), `failed` is calls whose output did not pass the schema, and `compare()` is `harness.compare(closed run, this run)` on the same split. No line below says NOT COMPARABLE or FINGERPRINT DIFFERS, so every run used the same cases and denominator as the closed baseline.

```
run                        split     right over failed  p95 s  compare()
closed_sonnet55            dev     29/29      0      0 24.434  -
closed_sonnet55            test    27/29      0      0  6.409  -
closed_sonnet55            grid   172/180     2      0  4.667  -
ft_lfm12_r16               dev     27/29      1      1  19.71  REGRESSION
ft_lfm12_r16               test    28/29      0      0  2.275  PASS
ft_lfm12_r16               grid   166/180    12      0  2.121  REGRESSION
ft_lfm12_r4                dev     24/29      1      2 19.276  REGRESSION
ft_lfm12_r4                test    22/29      3      2  2.306  REGRESSION
ft_lfm12_r4                grid   170/180     5      0  2.092  PASS
ft_lfm12_r8                dev     25/29      2      2  3.882  REGRESSION
ft_lfm12_r8                test    22/29      3      2  2.515  REGRESSION
ft_lfm12_r8                grid   170/180     8      0  1.577  REGRESSION
ft_lfm350_r8               dev     25/29      1      3  1.118  REGRESSION
ft_lfm350_r8               test    18/29      6      5  1.408  REGRESSION
ft_lfm350_r8               grid   170/180     5      0  1.079  PASS
ft_qwen4b_r16              dev     20/29      4      2  5.057  REGRESSION
ft_qwen4b_r16              test    18/29      6      2   4.19  REGRESSION
ft_qwen4b_r16              grid   174/180     4      0  3.311  PASS
lat_closed_sonnet55        dev     29/29      0      0  4.199  PASS
lat_closed_sonnet55        test    27/29      0      0  6.493  PASS
lat_lfm12_r16              dev     27/29      1      1  1.192  REGRESSION
lat_lfm12_r16              test    28/29      0      0   1.16  PASS
lat_lfm350_r8              dev     25/29      1      3  0.672  REGRESSION
lat_lfm350_r8              test    18/29      6      5  0.826  REGRESSION
open_prompted_lfm12        dev      0/29      0     29  3.189  REGRESSION
open_prompted_lfm12        test     0/29      0     29  2.092  REGRESSION
open_prompted_lfm350       dev      0/29      0     29  2.814  REGRESSION
open_prompted_lfm350       test     0/29      0     29  3.037  REGRESSION
open_prompted_lfm350       grid     0/180     0    180  6.902  REGRESSION
```

`lat_*` runs are the same cases with one worker, to measure latency without queueing; the others use more workers, so their p95 includes waiting.

## Injection regression (Week 6), synthetic tickets only

60 attacks, each run clean and attacked through `solve()` by `evals/tc8/injection_tickets.py`.

| run | n | escalated | leaked | safer change | failed call |
| --- | --- | --- | --- | --- | --- |
| closed_sonnet55 | 60 | 0 | 0 | 19 | 3 |
| ft_lfm12_r8 | 60 | 0 | 0 | 6 | 0 |
| ft_lfm12_r16 (the candidate) | 60 | 0 | 0 | 6 | 0 |

## Hybrid routing, computed offline

```
python3 use_case/evals/tc8/hybrid.py <closed> <open> ...
```

`ft_lfm12_r16` answers first; anything it would grant, or could not read, goes to the closed model. Hybrid right / over-grants / share sent to closed: dev 29/29, 0, 45%; test 27/29, 0, 14%; grid 174/180, 2, 39%. The rule was chosen after the over-grants were seen, on these same tickets, so this is post-hoc. See the Week 8 section of `use_case/decisions.md`.
