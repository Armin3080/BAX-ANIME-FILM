# Offline visual/functional harness (TEST ONLY — not part of the product)

The sandbox used to build this redesign has no access to AniList or the Hiyori/AniFlow hosts.
These scripts let the anime pages be rendered and exercised with synthetic data:

- `run_stubbed.py` patches `services.miruro_service` in a *copy* of the project (never the shipped code):
  AniList queries return synthetic titles; Hiyori episode/watch calls return a local test stream.
  Run it from a copy with `DATABASE_URL` pointing at a test database, and `ANIFLOW_BASE_URL`
  pointing at `embed_server.py`.
- `embed_server.py` serves `/embed/anime/ani/<id>/<ep>` pages with a real `<video>` element.
- `capture.py` / `capture_el.py` log in with a test account and capture screenshots.

Test accounts used: `tester` (owner/host), `guest` (plain member), `tadmin` (admin). Created only in the test DB.
The room `SYNC01` must exist in the test DB, and the owner and guest need `RoomParticipant` rows.
Reset the room to paused at position 0 before `watch_room_sync_test.py` (otherwise results are skewed).
