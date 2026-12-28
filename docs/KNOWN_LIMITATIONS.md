# Known Limitations

- The itinerary sequencer does not account for travel time between activities or venue opening hours.
- The remaining-slack pass is not told how many free itinerary slots remain before it selects additional activities.
- Travel data is mock data only; no live travel providers are connected yet.
- Mock prices for non-curated cities are illustrative and may not resemble real local prices.
- Mock activities do not model sunset times or venue opening hours.
- The planner uses leftover budget for extra activities; it does not upgrade flights or stays.
- Trip records, replay buffers, idempotency keys, and rate-limit counters are process-local. Run exactly ONE backend worker until M6 adds shared persistence.
- Mock coordinates use curated area points; provider results do not include routing or travel-time estimates between those places.
