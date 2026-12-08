# Release Notes — `v2.29.0` (Priority 17: IAS 36 & IAS 23)

- **IAS 36 Impairment of Assets (`modules/accounting/impairment.py`):** Cash-Generating Units (`CGU`), recoverable amount assessment (`max(FVLCD, VIU)`), impairment loss posting, and `IAS 36.114` depreciated historical ceiling on impairment reversals.
- **IAS 23 Borrowing Costs (`modules/accounting/borrowing_costs.py`):** Qualifying Asset capital projects under `Specific` (net of temporary investment income) and `General` weighted-average capitalization pools.
- **Period-Close Governance Gates #19 & #20 (`modules/accounting/prepayment_audit.py`):** Added `unassessed_asset_impairment` and `unposted_borrowing_capitalization` (**20 automated gates total**).
