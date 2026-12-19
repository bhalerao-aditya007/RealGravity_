# Benchmark Report: `decision_v7_550b_e2fast`

- **Suite:** `decision`
- **SUT SHA:** `36e5bf1d0a6a637e279eba41081ced70cadfb16a`
- **Task Set SHA-256:** `855c8156bbb8e329ae75afb502d87aa36d99427795c0a62659cea5dd8f86b032`
- **Metering Chain Valid:** `True` (29 calls)
- **Models:** `['nvidia/nvidia/nemotron-3-ultra-550b-a55b']`
- **Budgets:** tokens=250000, calls=80, wall_s=900.0

## Arm Summary

| Arm | Tasks | Runs | Pass@1 (95% CI) | Partial | Tokens | Calls | CPVC (tok) | Avg Wall (s) | INFRA | BUDGET | TIMEOUT | V-Prec | False Assur | AURC |
| --- | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `E2-het-fast` | 5 | 5 | 0.4000 [0.0000, 0.8000] | 0.610 | 59350 | 22 | 29675.0 | 138.07 | 0 | 0 | 0 | 0.3333 | 0.6667 | 0.6533 |

## Failure Taxonomy

- `E2-het-fast`: `{'wrong-logic': 3}`

## Per-Family Summary

- `E2-het-fast`: 5 families, family_pass@1=0.4000
