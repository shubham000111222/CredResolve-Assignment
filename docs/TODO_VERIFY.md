# Values to verify before any real use

Two categories, deliberately kept apart:

1. **Checked** — read from the official Ather product page on **2026-12-14**, recorded with the
   URL in `data/catalog.json` (`source_url`, `verified_on`, `verified_fields`). If Ather changes
   a price, these go stale the same day, so re-check before a customer-facing use.
2. **Not checked** — estimates, invented demo values, or commercial terms this project has no
   source for. Every one of these must be confirmed by a human before it reaches a customer.

The agent quotes whatever is in the catalog; it cannot tell the difference between a checked
figure and an estimate. That is why this list exists.

## Checked on 2026-12-14 (official pages)

Source pages: `atherenergy.com/rizta`, `atherenergy.com/450`, `atherenergy.com/apex`.

| Variant | Starting ex-showroom | IDC range (standard / long-range) | Top speed | 0-40 km/h |
|---|---:|---|---:|---:|
| Rizta S | ₹1,21,999 | 123 / 161 km | 80 km/h | 4.7 s |
| Rizta Z | ₹1,36,999 | 123 / 161 km | 80 km/h | 4.7 s |
| 450S | ₹1,35,999 | 122 / 161 km | 90 km/h | 3.9 s |
| 450X | ₹1,48,998 | 126 / 161 km | 90 km/h | 3.3 s |
| 450 Apex | ₹1,94,999 | 165 km | 100 km/h | 2.9 s |

Also checked: Rizta storage (34 L boot + 22 L frunk), the standard battery warranty (3 years /
30,000 km), and the fact that a 10-year battery warranty is sold as an AtherStack Pro add-on.

**Still city-dependent:** these are starting prices, before registration, insurance and
accessories, and they differ by city. The configurator or the showroom gives the binding number.

## Not checked — must be confirmed before use

| Item | Where it lives | Why it is unverified |
|---|---|---|
| Real-world range estimates | `real_world_range_km` in the catalog | Our own estimate (70 kg rider, Bengaluru traffic), not an Ather figure |
| Accessory prices — fast charger ₹8,500, top box ₹4,500, helmet ₹1,800 | `data/catalog.json` → `accessories` | No public price list consulted |
| Plans — extended warranty ₹5,999, battery protection ₹7,999, service pack ₹2,999 | `data/catalog.json` → `plans` | Illustrative |
| Finance assumptions — 9.5% p.a., 36 months, 10% down, ₹1,500 processing fee | `config/business.yaml`, catalog `finance_assumptions` | A model assumption, not a lender quote |
| Booking amount ₹2,500 | `config/business.yaml` | Demo value; the real booking amount is set by Ather |
| Offer codes `RIZTA-FAMILY-2026`, `COMMUTE-BOOST-2026`, `WARP-WEEKEND` | catalog `offers` | **Invented for the demo.** The agent will quote them. Delete or replace before any live use |
| Competitor facts (Ola S1, TVS iQube, Bajaj Chetak) | `config/business.yaml` → `competitors` | High-level and publicly known, confidence `medium`; re-check before quoting |

## How to fix

1. Edit `data/catalog.json`, or use the admin catalog editor (dashboard → Products), which
   writes a `catalog_overrides` row with no redeploy.
2. Run `make index` to re-index the knowledge base if KB text changed.
3. Update `source_url`, `verified_fields` and `verified_on` on the product you checked — the
   flag means "a human compared this to the source on that date", and nothing more.
4. Re-run `make eval`; the golden scenarios assert catalog figures, so stale expectations fail
   loudly instead of being quoted to a customer.
