# Demo corpus

Public-domain US government documents (17 U.S.C. §105) from the full corpus, built by `scripts/build_demo.py`.
Articles: US Department of Justice 2025-12-08 “U.S. Authorities Shut Down Major China-Linked AI Tech Smuggling Network”, US Department of Justice 2026-12-08 “Three Defendants Charged in Superseding Indictment with Conspiring to Divert U.S. Technology to China”, US Department of Justice 2026-03-19 “Three Charged with Conspiring to Unlawfully Divert Cutting Edge U.S. Artificial Intelligence Technology to China”, US Department of Justice 2025-08-05 “Two Chinese Nationals Arrested on Complaint Alleging they Illegally Shipped to China Sensitive Microchips Used in AI Applications”, US Department of Justice 2026-11-16 “Commerce-DOJ joint statement on Megaspeed (justice.gov copy; commerce.gov returns 403)”.

38 chunks, 111 extracted claims, 39 entities. Load with `YARN_DATA=demo uv run pin load`.
