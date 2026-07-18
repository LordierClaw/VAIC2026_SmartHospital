# US2 route recommender

US2 v3 recommends the order of already-authorized diagnostic service rooms. It does not select services, change clinical priority, or make a queue mutation. The runtime uses three CatBoost quantile predictors (`wait`, `service`, `tat`), composes their uncertainty by deterministic scenario sampling, and searches valid room sequences. If an artifact cannot be used, the existing catalog/queue heuristic remains available.

## Train locally

From the repository root:

```bash
python -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements-ml.txt
PYTHONPATH=backend backend/.venv/bin/python -m ai.us2.simulator \
  --output backend/ai_data/us2_candidates.csv
PYTHONPATH=backend backend/.venv/bin/python -m ai.us2.train \
  --dataset backend/ai_data/us2_candidates.csv \
  --output backend/ai/us2/artifacts/current
```

The trainer uses the first 60% of synthetic days for training, the next 10% to select hyperparameters, the next 15% for conformal-style additive calibration, and the final 15% as a locked temporal test. `manifest.json` records the split, selected config, feature contract, calibration, peak/priority subgroup metrics, and activation gates. The runtime only activates a model with `active=true` and `feature_version=us2-route-features-v3`.

Set `US2_MODEL_DIR` to serve another artifact directory. Model files are intentionally ignored by Git; publish reviewed artifacts through the team's model registry or Git LFS rather than ordinary source control.

## Safety and fallback

- Backend business rules continue to own room/service compatibility and queue state.
- The patient can override any recommendation with another eligible room.
- Missing, incompatible, inactive, or failed artifacts return `recommendation_source=heuristic`.
- Every recommendation and later selection is stored in `us2_route_decisions`; queue re-entry receives a new `queue_episode_id`.
- The bundled simulator and generated model are synthetic-only hackathon artifacts, not evidence for clinical or production use.

## Current synthetic model card

- Intended use: local hackathon demonstration of post-order route ranking.
- Prohibited use: diagnosis, test ordering, triage, access restriction, or real-patient autonomous routing.
- Predictors: CatBoost MultiQuantile p50/p90 for queue wait, service duration, and result TAT.
- Optimizer: exact permutation search up to six rooms; precedence-aware greedy seed plus bounded insertion search from seven rooms.
- Hard constraints: unique candidates, valid quantiles, room availability, and optional `must_follow_room_ids` clinical-pathway precedence.
- Travel: floor/zone cost adjusted by a patient mobility multiplier. Current demo multipliers are policy assumptions and must be locally validated before production use.
- Data: 84 simulated days, deterministic seed `20260718`; no PHI.
- Offline gates: each predictor must improve MAE over its baseline by at least 10%, and p90 coverage must be 87–93%.
- Runtime gates: feature version match and successful artifact load; all failures fall back to the heuristic.
