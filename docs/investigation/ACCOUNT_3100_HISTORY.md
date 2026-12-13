# Account `3100` (`Opening inventory offset`) — Full Source Trace & Audit History

**Date:** 2026-12-13  
**Ledger:** `Ledger ID: 1` (Base Currency: `AED`)  
**Account Attributes:** `code=3100`, `name="Opening inventory offset"`, `kind=equity`, `detail=True`, `control=True`, `active=True`  
**Current Posted Balance:** **`-708,000.00` AED**

---

## 1. Executive Conclusion

The **`-708,000.00` AED** credit balance on account `3100` is **100% legitimate** and represents the exact opening-balance equity offset for **4 opening stock movements** posted to **`1200` (`Inventory`)** on `2026-11-23`.

- **Capital injection contamination (`-2,200,000.00` AED):** Completely reversed in `v2.35.1` (`Entry #202`, `#204`, `#208`) and reclassified to `3900` (`Share Capital`) via `3990` in `v2.35.4` / `v2.35.5` (`Entry #242`).
- **Fresh install behavior (`test_fresh_v2355`):** `seed_demo.py` posts paid-in share capital directly to `3900`, leaving `3100 = 0.00` AED on fresh deployments.

---

## 2. Complete Line-by-Line Ledger Trace (`Ledger ID: 1`, 10 Posted Lines)

| Entry # | Date | Kind | Amount (AED) | Counterpart Account & Amount | Description | Status |
|---:|---|---|---:|---|---|---|
| `#131` | `2026-09-03` | `manual` | `-1,250,000.00` | `1110` (`+1,250,000.00`) | Capital & Working Liquidity Injection — Emirates NBD | Reversed by `#202` |
| `#202` | `2026-09-03` | `manual` | `+1,250,000.00` | `3990` (`-1,250,000.00`) | `[v2.35.1 REVERSAL] Entry #131` | Net `0.00` |
| `#132` | `2026-09-04` | `manual` | `-450,000.00` | `1120` (`+450,000.00`) | ADCB Regional Operating Account Funding | Reversed by `#204` |
| `#204` | `2026-09-04` | `manual` | `+450,000.00` | `3990` (`-450,000.00`) | `[v2.35.1 REVERSAL] Entry #132` | Net `0.00` |
| `#1` | `2026-10-03` | `manual` | `-500,000.00` | `1110` (`+500,000.00`) | Capital injection into Emirates NBD Corporate Bank (AED) | Reversed by `#208` |
| `#208` | `2026-10-03` | `manual` | `+500,000.00` | `3990` (`-500,000.00`) | `[v2.35.1 REVERSAL] Entry #1` | Net `0.00` |
| `#173` | `2026-11-23` | `opening_balance` (`historical_stock_opening_2026_11_23`) | **`-500,000.00`** | `1200 Inventory` (`+500,000.00`) | `opening / stock movement #96` | **Legitimate Opening Stock** |
| `#174` | `2026-11-23` | `opening_balance` (`historical_stock_opening_2026_11_23`) | **`-100,000.00`** | `1200 Inventory` (`+100,000.00`) | `opening / stock movement #97` | **Legitimate Opening Stock** |
| `#175` | `2026-11-23` | `opening_balance` (`historical_stock_opening_2026_11_23`) | **`-48,000.00`** | `1200 Inventory` (`+48,000.00`) | `opening / stock movement #98` | **Legitimate Opening Stock** |
| `#176` | `2026-11-23` | `opening_balance` (`historical_stock_opening_2026_11_23`) | **`-60,000.00`** | `1200 Inventory` (`+60,000.00`) | `opening / stock movement #99` | **Legitimate Opening Stock** |
| **Total** | | | **`-708,000.00`** | **`1200` Opening Layers = `+708,000.00`** | **Zero unverified postings** | **CLEAN** |

---

## 3. Guardrails & Reconciliations

- **Control Account Protection (`RL32` / `RL43`):** `3100` remains `control=True`; manual postings are blocked at model/signal level (`409 Conflict`), while `kind="opening"` / `kind="opening_balance"` entries require explicit provenance.
- **Subledger Parity:** `1200 Inventory` subledger layers (`838,373.75` AED total = `708,000.00` opening stock + `130,373.75` subsequent movements) match GL `1200` with **`0.00` variance** (`CLEAN 8/8`).
