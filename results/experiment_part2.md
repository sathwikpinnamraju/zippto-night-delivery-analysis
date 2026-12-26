# Experiment Part 2

Assigned user panel: 42,000 rows, including zeros. Treatment is free_delivery; control is control.

## 1. Margin by assigned user

Distinct night delivery fees: control: [25.]; free_delivery: [0.]

Night contribution margin per assigned user (free minus control): -12.477387; 95% CI [-14.155427, -10.799346]; p=4.1138844e-48; per 1,000 assigned users=-12477.39.
Code: per user sum of night-order contribution = 0.22*(GMV-discount)+delivery_fee-rider cost-7; Welch delta interval and normal test on user-level sums.

## 2. Frequency versus conversion

free_delivery: orders per night-ordering user=3.468516 (95% CI [3.418392,3.518640]); Q8 repeat=88.110964% (95% CI [87.169680%,89.052249%]); repeat numerator/denominator=4002/4542.
control: orders per night-ordering user=3.070267 (95% CI [3.022700,3.117834]); Q8 repeat=83.258021% (95% CI [82.158086%,84.357955%]); repeat numerator/denominator=3685/4426.

## 3. Novelty by week since launch

Lift is ratio of weekly night orders per all assigned users; CIs use independent user bootstrap within group.

Week 1: free=0.108399, control=0.079370, lift=36.5735% (95% CI [27.0425%,46.6505%]), night margin/user difference=-0.767706.
Week 2: free=0.100341, control=0.078892, lift=27.1882% (95% CI [18.1384%,37.0223%]), night margin/user difference=-1.176710.
Week 3: free=0.095364, control=0.085111, lift=12.0466% (95% CI [4.0805%,20.4076%]), night margin/user difference=-1.755530.
Week 4: free=0.090435, control=0.079035, lift=14.4234% (95% CI [6.1385%,23.2324%]), night margin/user difference=-1.498963.
Week 5: free=0.088302, control=0.080136, lift=10.1906% (95% CI [2.3243%,18.5143%]), night margin/user difference=-1.650376.
Week 6: free=0.091667, control=0.081475, lift=12.5093% (95% CI [4.5841%,21.5200%]), night margin/user difference=-1.626888.
Week 7: free=0.087970, control=0.081858, lift=7.4668% (95% CI [-0.4375%,15.8453%]), night margin/user difference=-1.831383.
Week 8: free=0.084226, control=0.084250, lift=-0.0289% (95% CI [-7.2108%,7.7739%]), night margin/user difference=-2.169831.
Linear treatment-by-week slope on weekly per-assigned-user night orders: -0.00337466/week (95% CI [-0.00463144,-0.00211788]), p=0.00020011338. Code: OLS interaction of treatment x week on group weekly means (descriptive; only 16 group-week cells).
Mean lift weeks 1-2=31.8808%; weeks 7-8=3.7190%; lift decay is assessed descriptively from these averages and the interaction slope.

## 4. Pre-launch adjustment

Raw night-order difference per assigned user (free-control)=0.09657667, 95% CI [0.06696033,0.12619301], p=1.6435899e-10.
CUPED theta=0.00417858; adjusted difference=0.09660404, 95% CI [0.06698871,0.12621937], p=1.6219252e-10; adjustment vs raw=0.00002736.
OLS night_orders ~ treatment + pre-launch orders, HC1 robust SE: treatment=0.09660415, SE=0.01511009, 95% CI [0.06698838,0.12621993], p=1.6228611e-10.
Pre-launch balance: orders/user free=3.407574, control=3.414123, difference=-0.006549 (p=0.82568032); share with any order free=86.818656%, control=85.766912%, difference=1.051744% (p=0.0017266727). Interpretation: imbalance can affect raw estimates; CUPED/adjusted estimates condition on prior activity. It does not remove unmeasured differences.

## 5. City effects and Holm correction

Bengaluru: Q12 lift=10.7359% (95% bootstrap CI [2.8862%,18.9822%]), p=0.0056677337, Holm p=0.011335467; margin/user difference=-12.852643 (95% CI [-15.725100,-9.980186]), p=1.7881411e-18, Holm p=7.1525643e-18.
Gurugram: Q12 lift=21.8788% (95% bootstrap CI [10.0145%,34.9461%]), p=0.00014499748, Holm p=0.00043499244; margin/user difference=-10.425765 (95% CI [-14.380532,-6.470998]), p=2.3781131e-07, Holm p=2.3781131e-07.
Hyderabad: Q12 lift=10.4676% (95% bootstrap CI [0.1923%,22.1373%]), p=0.05572748, Holm p=0.05572748; margin/user difference=-14.227281 (95% CI [-18.235766,-10.218796]), p=3.4855591e-12, Holm p=6.9711183e-12.
Mumbai: Q12 lift=18.1175% (95% bootstrap CI [9.3357%,27.7016%]), p=2.0356183e-05, Holm p=8.142473e-05; margin/user difference=-12.264887 (95% CI [-15.311894,-9.217880]), p=3.0354384e-15, Holm p=9.1063151e-15.
Holm adjustment controls family-wise error across the four city comparisons; city estimates are exploratory and less precise than the pooled estimate.

## 6. Scale-up scenario (extrapolation)

All-assigned users at control per-user night margin: estimated variable margin=1692534.47; less fixed store cost 2060800.00 gives total night margin=-368265.53. Extrapolation assumes observed per-user means scale linearly to all assigned users.
All-assigned users at free_delivery per-user night margin: estimated variable margin=1168484.23; less fixed store cost 2060800.00 gives total night margin=-892315.77. Extrapolation assumes observed per-user means scale linearly to all assigned users.

## 7. Bonus: day orders by night-user status (correlational)

Since launch day orders/user: had night order=False, mean=3.437303, users=33,032.
Since launch day orders/user: had night order=True, mean=3.439117, users=8,968.
This is correlational and subject to selection: users who choose night delivery may differ in underlying demand.

## 8. Plain-English summary

1. The free-delivery group changes night orders per assigned user by 0.096577 versus control (95% CI 0.066960 to 0.126193).
2. Week 1-2 average lift is 31.881% and week 7-8 is 3.719%; the weekly interaction slope is -0.00337466 orders per user per week.
3. CUPED changes the raw difference by 0.00002736; regression treatment effect is 0.09660415.
4. Variable night margin per assigned user differs by -12.4774 (free minus control), before fixed store cost.
5. Statistical intervals quantify sampling uncertainty under the analysis model; extrapolation adds assumptions about scale and unchanged behavior.
6. The main ways this could be wrong are treatment noncompliance, timestamp/order linkage errors, model assumptions, or chance imbalance in user demand.
