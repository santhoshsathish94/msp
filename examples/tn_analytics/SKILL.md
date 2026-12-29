# SKILL.md — Tamil Nadu Spatial Analytics (MSP Zero-Data Playbook)

- **Official Hospitals:** Filter `hospitals.is_official = true` to select verified CMCHIS government + private empanelled hospitals (excludes unverified OSM clinics).
- **Private Multi-Specialty Hospitals:** Filter `hospitals.is_official = true AND hospitals.ownership = 'private'` (lowercase, verified by `safeProfile`) and check `scale_tier` values from `safeProfile`.
- **Latest Digital Paying Power:** Use `district_economics_quarterly` filtered to the latest `(year, quarter)` (e.g., `year = 2026 AND quarter = 3`) for `spend_per_user_inr`.
- **Zero-Data Rules:** Always use explicit column names with lowercase `snake_case` aliases and an explicit `LIMIT <= 500`. Never query `address` or `name` (restricted / PII).
