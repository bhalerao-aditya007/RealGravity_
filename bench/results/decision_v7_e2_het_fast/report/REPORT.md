# Benchmark Report: `decision_v7_e2_het_fast`

- **Suite:** `decision`
- **SUT SHA:** `36e5bf1d0a6a637e279eba41081ced70cadfb16a`
- **Task Set SHA-256:** `855c8156bbb8e329ae75afb502d87aa36d99427795c0a62659cea5dd8f86b032`
- **Metering Chain Valid:** `True` (28 calls)
- **Models:** `['nvidia/nvidia/nemotron-3.5-lightning-30b-a3b']`
- **Budgets:** tokens=250000, calls=80, wall_s=900.0

## Arm Summary

| Arm | Tasks | Runs | Pass@1 (95% CI) | Partial | Tokens | Calls | CPVC (tok) | Avg Wall (s) | INFRA | BUDGET | TIMEOUT | V-Prec | False Assur | AURC |
| --- | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `E2-het-fast` | 5 | 5 | 0.2000 [0.0000, 0.6000] | 0.240 | 90279 | 21 | 90279.0 | 77.48 | 0 | 0 | 0 | N/A | 0.0 | 0.8433 |

## Failure Taxonomy

- `E2-het-fast`: `{'wrong-logic': 4}`

## Per-Family Summary

- `E2-het-fast`: 5 families, family_pass@1=0.2000
