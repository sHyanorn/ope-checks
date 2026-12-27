# The studies

The package grew from four studies of the [Open Bandit Dataset](https://research.zozo.com/data.html), a week of a fashion site's logs under a random policy and under Bernoulli Thompson sampling (BTS). An estimate of BTS from the random log can be checked there against the click rate BTS really had. The rules of each study were committed before its results.

| Study | Question | Result |
|---|---|---|
| [`obd`](obd-results.md) ([rules](../obd/PREREGISTRATION.md), [report](../obd/report.pdf)) | How much of the benchmark's gap comes from the target it evaluates? | On the two campaigns tested no gap was left to explain: IPS over the real click rate is 0.974 (0.915 to 1.036). The published target is not the policy that ran. |
| [`obd_rescore`](../obd_rescore/README.md) ([rules](../obd_rescore/PREREGISTRATION.md), [report](../obd_rescore/report.pdf)) | Do two published comparisons of estimators hold? | No. With each target probability on its own item and position, MIPS (w/ SLOPE) is closer than IPS in 91 of 500 runs; about 80% was published. "BLUE remains unbiased" is contradicted at the full size of the data. |
| [`obd_rescore2`](../obd_rescore2/README.md) ([rules](../obd_rescore2/PREREGISTRATION.md)) | Do two later papers with the same target hold? | One does: learned MIPS stays closer than IPS in most runs. The other flips: CHIPS, published as ahead of MIPS (w/ SLOPE), is closer than IPS in 61 of 500 runs, and MIPS in 88. |
| [`obd_coverage`](../obd_coverage/README.md) ([rules](../obd_coverage/PREREGISTRATION.md)) | Do intervals that resample rows cover 95%? | No. Under the dependence that the logs imply, rows cover 0.866 and 0.846 on two campaigns, and blocks of ten minutes 0.951 on both. Its rules were set with the results of `obd` known. |

To rerun them, use a checkout, Python 3.12 or later and `pip install -e ".[study]"`. The commands are in each README and, for `obd`, in [docs/obd-results.md](obd-results.md#reproduce).
