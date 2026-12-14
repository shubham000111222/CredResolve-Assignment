# Finance, EMI and total cost of ownership

## What finance looks like

Most Ather buyers finance part of the ex-showroom price. Typical structures:

- Down payment of 10-20%.
- Tenure from 12 to 48 months.
- Interest rates vary by lender and credit profile; our illustrative model uses 9.5% per annum.
- A processing fee of around ₹1,500 (illustrative) may apply.

Illustrative EMI at 9.5% for 36 months with 10% down, on the starting ex-showroom prices checked against the official Ather pages on 2026-12-14:

| Model | Ex-showroom | Illustrative EMI/month |
|---|---|---|
| Rizta S | ₹1,21,999 | ~₹3,517 |
| Rizta Z | ₹1,36,999 | ~₹3,950 |
| 450S | ₹1,35,999 | ~₹3,921 |
| 450X | ₹1,48,998 | ~₹4,296 |
| 450 Apex | ₹1,94,999 | ~₹5,622 |

A booking amount of ₹2,500 (illustrative) confirms a scooter order and is adjusted against the
final price. It is separate from the finance down payment.

**These are illustrative, not an offer.** The actual EMI depends on the lender, the customer's credit profile, the down payment and the on-road price (ex-showroom + insurance + registration + accessories). The showroom finance desk gives the binding quote.

## The EMI calculation

EMI = P × r × (1+r)^n / ((1+r)^n − 1), where P is the loan principal, r is the monthly interest rate (annual/12/100) and n is the number of months. The `estimate_emi` tool computes this from the catalog price — never quote an EMI from memory.

## On-road price, not ex-showroom

Customers often compare ex-showroom prices and get surprised at delivery. On-road price adds:

- Insurance (varies by city and insurer)
- Registration and road tax (state-dependent; many states give EV concessions)
- Accessories, if any
- Extended warranty or service pack, if chosen

If asked for an exact on-road price, say the ex-showroom figure from the catalog and explain the components, then offer to have the showroom confirm the on-road number for their city.

## Total cost of ownership argument

For a rider doing 30 km a day (about 900 km/month):

- Electricity: roughly ₹1,200-₹1,600/month at home tariffs.
- Petrol equivalent for a 45 km/l scooter at ₹105/l: roughly ₹2,100/month.
- Service: petrol scooters need oil and filter changes 2-3 times a year; Ather needs far less.

Savings are real but modest — roughly ₹700-₹1,200 a month for this usage. Do not oversell it; a customer who does their own maths should reach the same number.
