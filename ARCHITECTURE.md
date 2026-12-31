# B2W architecture

Use the [architecture map](docs/architecture.md) to distinguish the public demo,
the closed monitoring pilot, and the historical local stack.

### Portfolio activity CSV metadata

An activity export includes the selected UTC period and `history_limit_reached` on each row. If there are no retained events in the period, it emits one metadata-only row with the event columns (`day`, `symbol`, `added`, `updated`, `removed`) blank. This preserves the completeness warning without implying a measured zero-count event.
