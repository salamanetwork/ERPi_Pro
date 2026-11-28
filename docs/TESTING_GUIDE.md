# ERPi Pro — Testing Guide

## Full Test Suite (384 Tests)

```bash
cd erp-backbone
python manage.py test --noinput backbone modules/*
```

> Do not run `python manage.py test` without arguments; it only discovers 94 tests because `modules/*` apps are loaded dynamically via `compatibility.py`.

## Parallel Execution (CI)

```bash
cd erp-backbone
python manage.py test --noinput --parallel=4 backbone modules/*
```
