# Bug: average stock crashes for empty inventory

When no products are present, average_stock([]) in inventory/metrics.py raises ZeroDivisionError.
Expected: return 0 for empty input and keep the existing nonempty behavior.
Add a regression test in tests/test_metrics.py. Do not change other files.
