# Experiment analysis: Part 1
Assigned users: 42,000; all assigned users are included, including zero-order users.
Refund rows are attributed to each base order's city/date/hour through `refunds_clean` joined to `orders_clean`.
## Results
- **SRM:** free_delivery=21,098, control=20,902; chi-square=0.914667, p=0.33887924. Code: `counts = assignment.groupby('experiment_group').size(); scipy.stats.chisquare([free_n, control_n], f_exp=[total/2,total/2])`
- **Q12:** free_delivery=0.74670585 night orders/assigned user (95% CI 0.72464903,0.76876267); control=0.65012917 (95% CI 0.63036496,0.66989339); lift=14.8550% (bootstrap 95% CI 10.1364%,19.7600%); difference=0.09657667 (delta 95% CI 0.06696033,0.12619301); p=1.6435899e-10. Code: user-level mean, Welch-style delta SE and bootstrap ratio lift (10,000 resamples).
- **Night conversion:** free_delivery=21.528107% (95% CI 20.973487% to 22.082727%); control=21.175007% (95% CI 20.621140% to 21.728875%); difference=0.353100% (95% CI -0.430719% to 1.136919%); pooled two-proportion z=0.88292, p=0.37727946.
- **control night economics (before fixed store cost):** night orders=13,589; AOV=474.5427; GMV=6448561.05; discount=149115.64; delivery fees=339725.00; net revenue=1725602.99; rider=788162.00; packaging=95123.00; margin=842317.99; margin/night order=61.9853; margin/assigned user=40.2984; attributed refund GMV=-176362.27.
- **free_delivery night economics (before fixed store cost):** night orders=15,754; AOV=475.5359; GMV=7491593.21; discount=168963.30; delivery fees=0.00; net revenue=1610978.58; rider=913732.00; packaging=110278.00; margin=586968.58; margin/night order=37.2584; margin/assigned user=27.8211; attributed refund GMV=-202636.01.
- **Day orders per assigned user:** free_delivery=3.453929; control=3.421299; difference=0.032630 (95% CI -0.025977 to 0.091237); p=0.27516377.
## Code and data notes
SQL is printed at runtime under `User-level metric SQL`. User-level outcome metrics retain zero-order assigned customers through a left join. Margin here is before the fixed night store cost, as requested.
