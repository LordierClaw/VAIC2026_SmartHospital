# AI Datasets Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Produce richer linked synthetic hospital data and a multi-file ZIP export.

**Architecture:** Extend the deterministic seed in `backend/mock_data.py`; derive exports in `backend/app.py` using Python `csv` and `zipfile`. Verify schema, distributions, linkage, authorization, and archive contents in existing tests.

**Tech Stack:** Python standard library, SQLite, FastAPI, pytest.

## Global Constraints

- Synthetic data only; preserve existing user rows.
- Fixed seed and idempotent migrations.
- No new dependency.

### Task 1: Rich clinical and operational seed

**Files:** `backend/tests/test_mock_data.py`, `backend/mock_data.py`

- [ ] Add failing assertions for linked patient/staff profiles, vitals, structured clinical fields, operations, and feedback.
- [ ] Run the focused test and confirm missing schema failure.
- [ ] Add the minimum additive schema and deterministic seed rows.
- [ ] Run the focused test and confirm it passes.

### Task 2: Multi-dataset ZIP export

**Files:** `backend/tests/test_flow.py`, `backend/app.py`

- [ ] Add a failing ops-authenticated test requiring the datasets and manifest.
- [ ] Run the focused test and confirm 404 failure.
- [ ] Add one standard-library ZIP endpoint that exports normalized tables and derived queue/movement views.
- [ ] Run backend tests, frontend build, API smoke test, and restart the backend.
