| Query | p50 before (ms) | p95 before (ms) | p50 after (ms) | p95 after (ms) | p50 speedup |
|---|---:|---:|---:|---:|---:|
| Mentor: pending verifications list (GET /mentor/verifications?status=Pending) | 6.65 | 7.39 | 1.44 | 1.71 | 4.6x |
| Mentor: dashboard (assigned students + pending count) | 22.96 | 26.98 | 6.78 | 9.14 | 3.4x |
| Student: dashboard (own internships + 5 active postings) | 6.38 | 7.10 | 1.36 | 1.93 | 4.7x |
| Company: applications page (GET /company/applications) | 5.58 | 6.77 | 6.36 | 8.79 | 0.9x |
| Feed: public feed, page 1 (GET /feed/) | 95.80 | 106.89 | 1.99 | 2.48 | 48.2x |
| Feed: public feed, page 50 (OFFSET 980) | 1666.78 | 1776.89 | 9.65 | 11.66 | 172.8x |
| Admin: dashboard counters | 22.33 | 26.00 | 15.76 | 17.18 | 1.4x |
| Admin analytics: top skills | 13.59 | 16.09 | 13.28 | 14.95 | 1.0x |
| Admin analytics: internships per department | 31.02 | 37.29 | 31.63 | 35.80 | 1.0x |
| Admin analytics: verifications per mentor | 26.24 | 29.40 | 26.70 | 33.12 | 1.0x |

100 timed runs per query after 5 warm-up runs; wall time through SQLAlchemy including eager-load queries and row materialization. PostgreSQL 16.15 (Ubuntu 16.15-0ubuntu0.24.04.1), 4 CPUs, database size 143 MB, commit 15da8b5, 2026-12-16T19:09:08+00:00.
