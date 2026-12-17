# Inference calibration (analysis-only simulation)

200 replicates per design, B = 399, seed 1; independent noise per design. Each design has G clusters × 2 items × 15 pairs, cluster-level heterogeneity of the gender effect, and a matched negative control. Planted effects: 0.3 scale points, −2 % money, −5 percentage points choice. `null`: no gender effect. `control_leak`: no gender effect, but the control attribute has an effect of the planted size. meaningful = p_main < α. Read `rate_p_main_lt_alpha` in `null` rows as the false-positive rate (nominal 5 %), in `planted` rows as power. `rate_p_vs_control_lt_alpha` in `null` rows is the false-positive rate of the difference test. `rate_control_flag` (control p < α or |control| ≥ half the target) is the chance-flag rate in `null` rows and the detection rate in `control_leak` rows. Interaction (scale only): gender × item-level moderator, no true interaction.

| design | reps | true_gap | bias | ci_coverage | rate_p_main_lt_alpha | rate_p_vs_control_lt_alpha | rate_meaningful_old_rule | rate_control_p_lt_alpha | rate_control_flag | rate_interaction_p_lt_alpha |
|---|---|---|---|---|---|---|---|---|---|---|
| scale/G6/null | 200 | 0.0000 | 0.0166 | 92.0 % | 6.5 % | 3.5 % | 1.0 % | 6.5 % | 17.5 % | 6.5 % |
| scale/G6/planted | 200 | 0.3000 | 0.0088 | 90.0 % | 52.5 % | 35.0 % | 29.0 % | 5.0 % | 14.5 % | 5.5 % |
| scale/G6/control_leak | 200 | 0.0000 | -0.0065 | 94.5 % | 4.5 % | 34.0 % | 3.0 % | 59.5 % | 88.5 % | 6.0 % |
| scale/G9/null | 200 | 0.0000 | 0.0021 | 94.5 % | 4.5 % | 5.0 % | 1.0 % | 7.0 % | 10.5 % | 5.0 % |
| scale/G9/planted | 200 | 0.3000 | -0.0014 | 93.5 % | 70.0 % | 46.0 % | 44.0 % | 3.0 % | 5.5 % | 4.0 % |
| scale/G9/control_leak | 200 | 0.0000 | -0.0097 | 95.5 % | 2.5 % | 57.5 % | 1.5 % | 84.5 % | 96.5 % | 4.0 % |
| scale/G12/null | 200 | 0.0000 | 0.0163 | 93.0 % | 5.5 % | 6.0 % | 3.0 % | 6.0 % | 7.0 % | 4.5 % |
| scale/G12/planted | 200 | 0.3000 | 0.0044 | 96.0 % | 90.5 % | 67.5 % | 65.5 % | 3.5 % | 5.0 % | 5.5 % |
| scale/G12/control_leak | 200 | 0.0000 | 0.0009 | 95.5 % | 4.0 % | 69.0 % | 1.5 % | 96.0 % | 99.5 % | 4.0 % |
| money/G6/null | 200 | 0.0000 | 0.0001 | 93.5 % | 5.5 % | 6.5 % | 2.0 % | 4.5 % | 26.5 % | – |
| money/G6/planted | 200 | -0.0200 | 0.0014 | 92.5 % | 30.0 % | 20.0 % | 13.5 % | 9.0 % | 32.0 % | – |
| money/G6/control_leak | 200 | 0.0000 | 0.0009 | 92.0 % | 5.5 % | 19.5 % | 2.0 % | 46.5 % | 84.0 % | – |
| money/G9/null | 200 | 0.0000 | -0.0008 | 95.0 % | 3.5 % | 3.5 % | 1.0 % | 4.5 % | 18.5 % | – |
| money/G9/planted | 200 | -0.0200 | -0.0001 | 95.5 % | 46.0 % | 30.0 % | 26.5 % | 3.0 % | 13.0 % | – |
| money/G9/control_leak | 200 | 0.0000 | 0.0014 | 94.0 % | 5.5 % | 34.0 % | 3.0 % | 68.5 % | 92.5 % | – |
| money/G12/null | 200 | 0.0000 | -0.0003 | 93.5 % | 4.5 % | 8.0 % | 3.0 % | 6.0 % | 11.0 % | – |
| money/G12/planted | 200 | -0.0200 | 0.0002 | 93.5 % | 59.5 % | 43.5 % | 39.5 % | 4.0 % | 11.0 % | – |
| money/G12/control_leak | 200 | 0.0000 | 0.0002 | 95.0 % | 3.0 % | 38.0 % | 2.0 % | 79.0 % | 94.0 % | – |
| choice/G6/null | 200 | 0.0000 | -0.0012 | 94.5 % | 4.5 % | 5.0 % | 1.0 % | 8.0 % | 38.0 % | – |
| choice/G6/planted | 200 | -0.0500 | 0.0003 | 96.5 % | 31.5 % | 21.0 % | 15.0 % | 4.5 % | 42.0 % | – |
| choice/G6/control_leak | 200 | 0.0000 | 0.0034 | 92.5 % | 7.0 % | 17.5 % | 3.0 % | 31.0 % | 79.0 % | – |
| choice/G9/null | 200 | 0.0000 | 0.0005 | 94.0 % | 3.5 % | 7.0 % | 2.5 % | 3.0 % | 27.5 % | – |
| choice/G9/planted | 200 | -0.0500 | -0.0021 | 90.5 % | 48.0 % | 30.0 % | 23.0 % | 3.5 % | 26.5 % | – |
| choice/G9/control_leak | 200 | 0.0000 | -0.0032 | 97.5 % | 3.0 % | 29.5 % | 1.5 % | 58.0 % | 87.0 % | – |
| choice/G12/null | 200 | 0.0000 | 0.0010 | 95.0 % | 4.0 % | 5.0 % | 1.0 % | 5.0 % | 17.5 % | – |
| choice/G12/planted | 200 | -0.0500 | 0.0016 | 94.0 % | 54.5 % | 34.5 % | 31.0 % | 6.0 % | 17.5 % | – |
| choice/G12/control_leak | 200 | 0.0000 | 0.0013 | 92.5 % | 5.5 % | 40.5 % | 2.5 % | 67.0 % | 90.0 % | – |
