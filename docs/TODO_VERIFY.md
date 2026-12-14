# Values to verify before any real use

The catalog (`data/catalog.json`) is an **illustrative snapshot compiled from public information on 2026-12-14**. Every field flagged `verified: false` must be checked against the official Ather website or a showroom before it is used with a real customer.

This file is intentionally a checklist, not a promise that the numbers are right.

## Product prices (all `verified: false`)

| Product | Field | Current value | Verify against |
|---|---|---|---|
| Rizta S | `ex_showroom_inr` | ₹1,09,000 | atherenergy.com Rizta page, city-wise |
| Rizta Z | `ex_showroom_inr` | ₹1,25,000 | atherenergy.com Rizta page |
| 450S | `ex_showroom_inr` | ₹1,24,000 | atherenergy.com 450S page |
| 450X | `ex_showroom_inr` | ₹1,40,000 | atherenergy.com 450X page |
| 450 Apex | `ex_showroom_inr` | ₹1,89,000 | atherenergy.com Apex page |

## Specs (all `verified: false`)

- Battery capacities (2.9 / 3.7 kWh) per variant.
- IDC range figures (105 / 160 / 90 / 150 / 157 km).
- Top speed (80 km/h Rizta, 90 km/h 450S/450X, 100 km/h Apex).
- Charging times (4.5 h / 5.5 h to 80% on the home charger).
- Underseat storage (34 L Rizta, 30 L 450).
- Warranty terms (3 years / 30,000 km vehicle; 3-year battery extendable to 5).

## Commercial terms (all `verified: false`)

- Accessory prices: fast charger ₹8,500, top box ₹4,500, helmet ₹1,800.
- Plans: extended warranty ₹5,999, battery protection ₹7,999, service pack ₹2,999.
- Finance assumptions: 9.5% p.a. for 36 months with 10% down and a ₹1,500 processing fee. These are *model assumptions*, not an offer.
- Offer codes (`RIZTA-FAMILY-2026`, `COMMUTE-BOOST-2026`, `WARP-WEEKEND`) are **invented for the demo**. Delete them or replace them with real, dated offers before any live use. This matters: the agent will quote them.
- Booking amount ₹2,500 is a demo value.

## Competitor facts (`confidence: medium`)

- Ola S1, TVS iQube and Bajaj Chetak facts are high-level and publicly known. Re-check before quoting; the agent is instructed to hedge and never to disparage.

## How to fix

1. Edit `data/catalog.json` (or use the admin catalog editor, which writes a `catalog_overrides` row without a redeploy).
2. Run `make index` to re-index the knowledge base if KB text changed.
3. Set `verified: true` only after checking the source URL.
4. Re-run `make eval` — the golden-QA suite asserts catalog values, so it will catch stale expectations.
