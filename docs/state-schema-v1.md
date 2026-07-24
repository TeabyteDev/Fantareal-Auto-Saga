# Auto Saga state schema v1

The public state returned by `autoSaga.getState` contains:

- `schemaVersion`: fixed to `1`.
- `settings`: sanitized values loaded from namespaced `storage.settings/settings.json`.
- `session`: generated session id plus current `cardUid`, display name, and start time.
- `turn`: completed generated turn count.
- `events`: at most 50 short event summaries.
- `lastChoice`: pending, selected, or cancelled choice state.
- `history`: at most 120 GM/choice/system records.

The persisted data file is `storage.data/state.json`. It intentionally excludes full role-card content, recent host chat messages, provider settings, credentials, absolute paths, and database objects. Card details and recent messages are requested from Host Context for each generation and discarded after prompt construction.
