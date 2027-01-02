# Snipe-IT Integration Product Specification

## Overview

This document defines the target product behaviour for the Snipe-IT integration. It is a product specification rather than a technical design.

The Snipe-IT integration connects the personal management system with a self-hosted Snipe-IT instance to provide comprehensive gear and asset management. It leverages the existing integration architecture (event bus, outbox pattern) and the outdoor logbook's gear management capabilities.

## Product Goals

1. Establish a bidirectional synchronization of gear items, treating Snipe-IT as the source of truth.
2. Enable seamless tracking of asset maintenance via the `GEAR_MAINTENANCE` journal type.
3. Facilitate automated gear checkouts in Snipe-IT when gear is used during recorded activities (via the new `GEAR_USAGE` journal type).
4. Integrate into the generic integrations dashboard seamlessly alongside Google and Strava.

## Product Principles

1. **Snipe-IT is the Source of Truth**: For gear items and maintenance records, Snipe-IT is the canonical record.
2. **Standard Integration Patterns**: Use the existing Redis Streams event bus and outbox pattern.
3. **Pluggable Integration UI**: The integration follows the generic integrations dashboard pattern.

---

## Part 1: Authentication & Configuration

Unlike Google or Strava which rely on fixed API endpoints, Snipe-IT is a self-hosted platform.

### Connection Setup

1. **Base URL Configuration**: The user must provide their Snipe-IT instance's Base URL during the setup flow on the integrations dashboard.
2. **OAuth Authentication**: The integration uses Snipe-IT's OAuth 2.0 (Passport) authentication. Once the Base URL is provided, the user is redirected to their Snipe-IT instance to authorize the application.
3. **User Mapping**: Because Snipe-IT checkouts require a specific user context, the system will prompt the user during setup to configure which Snipe-IT user they map to. This ensures all checkouts are assigned correctly.

---

## Part 2: Gear Items Sync (Two-Way)

Snipe-IT "Assets" map directly to the system's `gear_items` entity.

### Sync Rules

- **Snipe-IT is the Source of Truth**: New assets created in Snipe-IT sync to the personal management system as new gear items.
- **Two-Way Edits**: Any edits made to a mapped gear item in the personal management system will sync back to Snipe-IT, and vice versa.
- **Field Mapping**: Only the existing fields on the `gear_items` table are supported. No new fields will be added to accommodate Snipe-IT specific data.
- **Sync Mechanisms**:
  - The system relies on **Snipe-IT Webhooks** for real-time updates.
    - Configure Snipe-IT's **General** (Slack-compatible) webhook with the URL shown in the integration's **Webhook URL** dialog (`/api/integrations/snipeit/webhook/<token>`).
    - Snipe-IT webhooks carry no signature, so the URL contains a secret, per-user token. A notification is accepted only for a known token, and syncs the asset for that token's owner only; any other URL returns 404 so the endpoint's existence is not revealed.
    - **Regenerate** in the Webhook URL dialog issues a new token after confirmation. The previous URL stops working immediately, so the new URL must be saved in Snipe-IT.
    - Snipe-IT sends Slack-format messages and only on checkout, checkin, acceptance and audit. Each message that links an asset (`<base>/hardware/<id>`) triggers a sync of that asset; the settings-page test message and non-asset notifications are acknowledged and ignored.
  - A **Periodic Sync** acts as a backup (similar to the Strava integration) to catch missed webhook events, and is the only path for asset creation, edits and maintenance changes, which Snipe-IT does not send as webhooks.
    - When periodic sync is enabled on the Snipe-IT worker (`ENABLE_PERIODIC_SYNC`), every `SYNC_INTERVAL_HOURS` (default 6) it syncs the assets and maintenance records of every user whose Snipe-IT connection works. Each sync appears in the user's sync history.
    - Each run fetches only the assets and maintenance records changed in Snipe-IT since the last sync that completed. At least once a week, and whenever a sync has no completed sync to resume from, a run re-imports everything instead, catching changes Snipe-IT does not date, such as a renamed model or manufacturer. Unchanged assets and maintenance records are skipped, so a run creates no duplicates and does not undo a local edit that Snipe-IT has not changed.
    - Maintenance records deleted in Snipe-IT are noticed on every run, and a maintenance record not yet imported — because its asset arrived in the same run, or its journal was deleted — is retried on every run whether or not it changed.
    - Assets and maintenance records sync side by side. A maintenance record logged on an asset that is new in the same run is imported in that run, once its asset exists in the app: the first sync of an asset also imports its maintenance records. If that fails, for example because Snipe-IT is rate limiting, the record arrives one run later.
- **Text Encoding**: Snipe-IT HTML-escapes text in API responses but stores what it is sent, so asset names, models, manufacturers, serials and asset tags are decoded once on import and sent unescaped.

---

## Part 3: Asset Maintenance Sync (Two-Way)

Snipe-IT allows logging maintenance on assets. These map to the `GEAR_MAINTENANCE` journal type.

### Sync Rules

- **Mapping**: A `GEAR_MAINTENANCE` journal has one Snipe-IT maintenance record for each gear item it lists. A maintenance record entered in Snipe-IT is imported as its own journal, unless it is one of a bulk.
- **Bulk maintenance**: Snipe-IT's bulk form makes one record per asset and links them with nothing. Records with the same title, notes, maintenance type, start date and completion date, on different assets, are taken as one bulk and imported as one journal listing all their gear.
  - The first record to arrive makes the journal. The others add only their gear item, so what was edited on the journal meanwhile stays. The gear they add shows in the journal's history as a system change.
  - The journal follows the record it was made from. Later edits in Snipe-IT to the others do not change it. Once that record is edited, new records like it now join too, and ones like the others still do.
  - A record still joins the journal after it was edited here, merged into another journal, or lost the record it was made from. If its bulk was merged into another journal, it keeps its own details in Snipe-IT, as the merged records do.
  - A second identical record of an item the journal already lists gets its own journal. So does a record without a start date, since alike but undated records may be years apart, and one whose journal is no longer a `GEAR_MAINTENANCE` journal.
  - Journals imported before this rule stay separate; they can be merged.
- **Two-Way Sync**:
  - Creating a maintenance record in Snipe-IT creates a journal, or adds its gear to the journal of its bulk.
  - Creating a `GEAR_MAINTENANCE` journal in the personal management system creates a maintenance record in Snipe-IT on the asset of each gear item it lists. An item not synced with Snipe-IT gets none, and holds back none of the others.
  - Edits to a journal are pushed to every record it holds, field by field. An edit also creates the record of any listed item without one, such as an item just added.
  - Merging two journals keeps one record for each gear item, and the merged journal holds them all.
    - An imported journal's record is not rewritten by the merge. From then on it is sent the fields edited on the merged journal. Each imported record is kept, also when both are of the same item.
    - A record the app created is sent the merged journal's details. It becomes a merged alias when either journal was imported.
    - When the merged journal has another record of the same item, one the app created is deleted with the absorbed journal. An imported record is the one kept. A record the app found in Snipe-IT instead of creating, by its asset, title and date, is kept too, since it may have been entered by hand.
    - The record of gear deleted in the app is kept. The record of gear the user had removed from the absorbed journal is deleted with it.
  - A record Snipe-IT rejects holds back none of the journal's others; the push is retried for it.
  - Removing a gear item from a journal deletes its record in Snipe-IT. The record is kept, and still takes the journal's edits, when a merge or a move in Snipe-IT took the item off the journal rather than the user, when the gear itself was deleted here, when Snipe-IT shows the record on another asset or refuses the delete, or when it is the journal's last record and the item replacing it could not be given one.
  - An item put back while its record is being deleted keeps the record if Snipe-IT still has it, and otherwise gets a new one.
  - When the removed item's record is the one the journal was imported from, any copy an earlier echo left of it is deleted too, and the oldest of the journal's other records still in Snipe-IT takes its place, one of a listed item first. That record is sent the journal's details: the next import would otherwise read its own, kept from before a merge, as edits made in Snipe-IT.
  - Removing the Event type from an imported journal, or moving it to another calendar, keeps its link to the record. A later import does not bring the type back, nor change the event on the other calendar.
  - A record whose gear item is not known is looked up in Snipe-IT. When it is on gear the journal does not list, or is gone from Snipe-IT while the journal lists several items, no record is created for that journal: the record could be any item's.
  - A record moved in Snipe-IT to the asset of another item the journal lists becomes that item's, and the item it left gets a record of its own.
  - Edits to a journal imported from Snipe-IT are pushed to the record it was imported from (`snipeit_maint:{id}` on its external event link), even when an earlier echo left a copy of that record in Snipe-IT. The records of its other items are held as merged aliases (`journal_merged_aliases`), never as push rows: a push row on an imported journal reads as an echo.
  - What a journal takes from the record it follows is not an edit of the journal, so it is not sent to its other records. Nor are its dates while a change of the owner's timezone is settling.
- **Maintenance Types**: Every Snipe-IT maintenance kind has its own `GEAR_MAINTENANCE` type, so a record's kind survives import and push unchanged. Snipe-IT (up to 8.4) stores the kind as the free-text `asset_maintenance_type`.

  | Snipe-IT | Journal `maintenance_type` |
  |---|---|
  | Maintenance | routine maintenance |
  | Repair | repairing gear |
  | PAT Test | routine inspection |
  | Upgrade | upgrading gear |
  | Calibration | calibration |
  | Software Support | software support |
  | Hardware Support | hardware support |
  | Configuration Change | configuration change |

  - `retiring gear` has no Snipe-IT kind and is sent as `Maintenance`. A re-import keeps `retiring gear` while the record is still `Maintenance`; any other kind replaces it.
  - An unknown or missing kind imports as `routine maintenance`.
  - Imports synced under the earlier, lossy mapping are re-synced and corrected by the next full maintenance sync.
- **Deletion**: Deleting a `GEAR_MAINTENANCE` journal removes the maintenance record it is linked to, so the deletion is not undone by the next sync. Deletion means the same thing whichever way the journal and the record came to be linked.
  - Every record the journal pushed is deleted, and its sync row and any claim go with it. A record Snipe-IT says it no longer has counts as deleted.
  - The record an **imported** journal came from, and every other record it holds, is deleted too. Snipe-IT is where that record was entered, so this removes history from it — but leaving it would only import it again as a new journal, which is the deletion undoing itself. Its records are named on the deletion event, because an import's sync row names no journal and nothing else survives the deletion to connect the two.
  - A journal linked to a record whose edit was echoed into a second record has both deleted: each is reached by its own route.
  - A record a live journal holds is never deleted. That is what a deletion event delivered twice, or one that crosses a sync that has just imported the record again, would otherwise take.
  - Nothing is deleted for a journal that pushed no record. A claim is all a push that failed before recording its record leaves, and it is removed unused: matching a record by title and start date could delete one entered by hand.
  - A record the system is not allowed to delete keeps its sync row, so it reappears on a later sync as a new journal rather than being lost silently.
  - **A record no live journal holds is imported as a new journal**, whether its sync row names a journal that is gone or names none at all, and whether or not the record has changed since. The unchanged case matters most: a record nobody has edited would otherwise match its stored hash and be skipped on every sync, present in Snipe-IT and invisible here with nothing to say so. This recovers records orphaned before the system deleted them and records a forbidden delete left behind, and is why a journal deleted while its record was being posted has that record deleted instead of recorded.
  - A push whose journal is deleted before it posts gives up instead: it neither claims, links nor posts. A journal is held against deletion while its record's sync row is being written, so the deletion always sees the row it has to clean up.
  - An import's sync row is answered by the journal link the created journal carries. A row that has gone fifteen minutes without one — because the journal it made has been deleted, or because the create was lost — has its record imported again as a new journal. Inside that window the record is left for the next sync instead, since the link normally arrives within seconds.
  - **Only the latest event for a record is applied.** Each event carries the hash the worker recorded on the record's sync row when it sent it, and the backend applies it only while the row still records that hash; an event a newer one has replaced is skipped. Events for a record can arrive out of order — one delivered and not acknowledged before the backend's consumer stopped is redelivered after newer ones — and applying it late would put the record's older state over the journal with no later sync to correct it. An event for a record whose row has since gone, because the record was deleted, is skipped for the same reason.
- **Records deleted in Snipe-IT**: A full maintenance sync forgets the records Snipe-IT no longer has, so their sync rows do not outlive them.
  - Only a listing that ran to the end is used, and each record it did not return is looked up before it is forgotten: an offset-paged listing can skip a record created or deleted while it ran. Nothing is written to Snipe-IT.
  - A gone record's sync row is deleted unless a live journal holds the record. This removes the rows of records deleted by hand, including the echoes created before imports stopped being pushed back, and the duplicates left by the June 2026 push retries.
  - The row of a record a live journal holds (by its link, an alias, or as one it pushed) is kept. It is what makes that journal's next edit update its record (which reports the record missing) rather than post a new record and bring back what was deleted.
  - A row another user's live journal holds is left to that user's sync, which asks their own Snipe-IT. A row no journal holds would be imported as a new journal by any user's sync, so forgetting it changes nothing for anyone.
- **Local-Only Fields**: Snipe-IT has no activity types or retirement reason, so a re-import leaves a journal's `activity_types` and `retirement_reason` untouched.
- **Deduplication**: Uses the `SyncMetadata` table to map the internal journal ID to the external Snipe-IT maintenance ID.
  - **Gear item**: Each record's sync row names the gear item the record is for (`reference_data.gear_item_id`), so a record moved to another asset in Snipe-IT can be told from a gear item removed from the journal. Every maintenance sync fills it in from the listing for rows that do not name one of their journal's items, and only with an item the journal lists. The row also names the journal that listed it (`reference_data.listed_by_journal_id`), and stops naming it when a merge or a move in Snipe-IT takes the item off the journal, so an item the user removed can be told from one the journal lost or never had.
  - **Retries**: A push claims the record it creates before posting it. A claim row (`snipeit_maintenance_claim`), one per journal and asset, holds the asset, title and start date sent, and is replaced by the record's own row once that is written. An attempt that fails after posting keeps its claim, marked failed: Snipe-IT may have created the record even though the response was lost.
  - A push that finds any claim of its journal still pending, and touched in the last five minutes, is retried later rather than posting a second record. A claim left by a worker that crashed is retaken after that.
  - Before posting, the asset's Snipe-IT maintenances are searched for a record with the same title (HTML-decoded) and start date. Both the values being sent now and those an earlier failed attempt sent are checked, so a journal edited between attempts still finds its record. The first match no other journal holds is linked instead of posting a new record. A record entered by hand with the same title and date is linked the same way.
  - A linked record keeps what its creator sent: a failed attempt's values from before an edit, or a hand-entered record's own. When those differ from the journal's, the journal's values are sent to the record. An edit made while the journal had no sync row was never sent, so this is the only way it reaches Snipe-IT. The push row records the hash of what the record holds, and a redelivered push compares it again, so a failed update is retried with the event.
  - A record is held when a sync row names it: another journal's record, or an import, which belongs to its imported journal. It is also held when it matches a claim of another of the user's journals, since that journal's failed attempt may have created it.
  - The search reads the first 500 records per asset. When the maintenance list cannot be read (403/404), the record is posted without linking.
  - The inbound maintenance sync checks claims before importing a record it has no sync row for. A record that exactly one of the user's journals' claims matches is linked to that journal instead of imported. This covers a record whose response was lost, and one fetched before its push recorded it. A record that several claims match is left unimported, and a later sync looks again once those pushes resolve. A claim whose journal already has its record of that gear item is spent and ignored, so it can never link a second one. A claim made for an asset whose gear the journal no longer lists is ignored as well, as the push ignores it.
  - Known gaps:
    - A push whose search missed a matching record (beyond the first 500) can still create a second record. This is logged as a warning, and that record imports as a separate journal.
    - A journal deleted while its push was failing has its claim removed, but whether that push's lost POST created a record is unknowable, so a record it did create imports as a new journal.
    - A record that a journal's push recorded before that journal was deleted, and which the deletion could not remove, imports as a new journal on the next full sync rather than staying hidden.
    - A journal deleted in the moment between its record being posted and being recorded has that record deleted, but nothing retries that delete if it fails. The record then imports as a new journal, as a record left by any other lost attempt does.
    - A full sync that imports a record in the moments before its journal's deletion is handled can win the race: the new journal's link arrives first, so the deletion leaves the record in Snipe-IT with that journal holding it, and the deleted journal comes back as a new one. That is visible rather than a silent loss. The opposite order is safe — once the deletion has removed the record's row, the create that sync sent is skipped, so it cannot bring back a journal for a record that is gone.
- **Loop Prevention**: A record must never travel back to the system it came from.
  - A journal imported from Snipe-IT (linked to the user's own synthetic Snipe-IT maintenance calendar) never has the record it was imported from created in Snipe-IT again.
  - A journal update the inbound sync applied (`changed_by` is `snipeit_maintenance`) is not pushed; only a user's edit is.
  - A push of the record's own state changes nothing when it is next imported, so no journal update follows it.
  - A Snipe-IT record created from a journal is skipped by the inbound sync rather than imported as a second journal.
- **Dates**: Snipe-IT maintenance dates are calendar dates. An import stores each as the instant of local midnight in the user's configured timezone (UTC when none is set), the zone every push reads dates in (see Part 4), so a round trip never moves a date.
  - The zone is part of an import's version hash, so changing the user's timezone re-anchors imported dates at the next full maintenance sync. Until then a push reads them in the new zone, like every other date sent to Snipe-IT.
- **Text Encoding**: Snipe-IT HTML-escapes text in API responses but stores what it is sent, so titles and notes are decoded once on import and sent unescaped.

---

## Part 4: Gear Usage & Checkouts

A new journal type `GEAR_USAGE` will be introduced. This type can be added to travel, trip, or outdoor activity journals to record gear being utilized.

One `GEAR_USAGE` journal lists **many gear items**, each with its own optional buffer dates (#1574), so the gear used on a trip lives on that trip's own journal. Snipe-IT gets one checkout and check-in per **(journal, asset) pair**, keyed `snipeit_checkout:{asset}:{journal}` / `snipeit_checkin:{asset}:{journal}`: every rule below applies to each gear item on its own. A gear item whose gear is not synced to Snipe-IT is skipped; the journal's other items still sync.

### Sync Rules

- **Outbound Only**: `GEAR_USAGE` journals sync **to** Snipe-IT as a "Checkout" to the mapped user. We do not sync inbound "Checkin" data **from** Snipe-IT.
- **Return Behavior**: The personal management system actively **checks the asset back in** to Snipe-IT when the usage period ends — Snipe-IT does not auto-return assets at `expected_checkin`, so the asset would otherwise stay checked out indefinitely. A check-in is triggered when any of the following occur:
  - The usage period ends — a periodic sweep checks in assets whose resolved check-in date has passed.
  - The `GEAR_USAGE` journal is deleted (every asset it still has out is returned).
  - A gear item is removed from the journal, or the journal loses the `GEAR_USAGE` type, while its asset is still out: that asset is returned and the pair forgotten, so adding the item back records a new checkout. A removed item whose checkout and check-in are both recorded is left as history — Snipe-IT's log cannot be edited. A failed checkout attempt for a removed item may still have checked the asset out, so it is returned while Snipe-IT shows it out to the mapped user and no other pair may hold it.
  - The `GEAR_USAGE` journal is updated such that the usage period is now in the past.
  - On creation, if the check-in date is already in the past, the checkout and check-in are recorded immediately.

  Check-ins are idempotent (tracked via `SyncMetadata`), so an already-returned asset is never checked in twice.
- **Historical Dates**: Checkouts and check-ins are recorded in Snipe-IT on the dates the gear was actually used, so past usage (e.g. an imported logbook) shows real return dates.
  - Snipe-IT stores dates and times without a timezone, in its server's zone, and its API does not say which zone that is. Every date and time sent to Snipe-IT is therefore read in the **user's configured timezone** (UTC when unset), even for an event recorded in another zone. One zone keeps a checkout's time and the date its log entry is matched on (see Existing Snipe-IT History) on the same day. Journal dates are stored as the UTC instant of a local midnight, so taking their UTC date would land a day early east of UTC.
  - `checkout_at` is the local date **and time** of the checkout (`YYYY-MM-DD HH:MM:SS`); Snipe-IT keeps it as the asset's last checkout and the checkout log's date. `expected_checkin` and the check-in's `checkin_at` are local calendar dates.
  - Snipe-IT's check-in API only accepts a date: it adds its own current time to `checkin_at`, and only dates the check-in's log entry with it. The asset's own last check-in is always set to the moment the check-in is posted, and a checkout sets its last checkout to `checkout_at` even when that is older than the asset's real last use.
  - **Asset dates are restored**: before checking an asset out, the asset's last checkout and last check-in are read and kept on the checkout `SyncMetadata` row (`asset_dates_before`). After the check-in is posted, both are set (`PATCH /hardware/{id}`) to the later of that kept value and the usage's own checkout and check-in time, so importing an older trip never makes an asset look less recently used.
    - The dates are kept before the checkout is posted, so a checkout whose response was lost, and is linked when retried, still restores them. A checkout re-recorded on the same asset (its date changed, or retried) keeps the dates read before its first attempt; one moved to another asset reads that asset's.
    - A checkout recorded before dates were kept, or linked to history the worker did not post, is restored against the asset's dates read just before the check-in. Such a linked checkout's last checkout is left as Snipe-IT has it.
    - A restore that fails on a transient error (still rate limited after the client's retries, a 5xx, a timeout) never fails the check-in. It is kept on the check-in `SyncMetadata` row (`pending_asset_dates`) and sent again by the pair's next sync — the periodic sweep or an update of the journal — before anything else is done for that pair. The retry first reads the asset and leaves alone any date Snipe-IT shows as later than the failure, so a checkout or check-in made since is never undone. A restore Snipe-IT rejects is only logged.
    - Restoring is best-effort: the check-in is already recorded, so a failed read or update leaves only these dates wrong. A check-in caused by deleting the journal leaves them as Snipe-IT set them.
  - `checkin_at` is sent only once the check-in date has passed in every timezone (it is before today at UTC−12). Snipe-IT's server timezone is unknown, so a more recent return is stamped at the server's time rather than risk sending a date the server reads as the future. A check-in caused by deleting the journal is always stamped at server time.
  - The dates sent are recorded, as dates, on the checkout and check-in `SyncMetadata` rows (`reference_data`). Changing only the time of a checkout on the same day is therefore not re-recorded.
- **Date Changes**: Snipe-IT cannot edit or delete its activity log, so updating a `GEAR_USAGE` journal only adds history that is missing:
  - If the checkout date changes after the asset was checked in, a new checkout and check-in are recorded on the new dates. The earlier pair stays in Snipe-IT.
  - A check-in that has not happened yet uses the updated check-in date.
  - An update that arrives while another worker is recording the same journal's checkout or check-in is retried once that finishes, so a newer date is never dropped. A lock left by a worker that crashed is retaken after five minutes, and the event is still being retried at that point.
  - Not re-recorded: a change to only the check-in date of an already checked-in journal; a checkout recorded before dates were stored; and a checkout whose check-in failed terminally (403/404), since the asset may still be checked out.
  - A checkout date changed while the asset is still checked out is re-recorded once the asset is checked in, whether by that update, a later one or the periodic sweep. Snipe-IT refuses to check out an asset that is already out, so the corrected pair follows the return. For the same reason a recorded pair is only released for re-recording while Snipe-IT shows the asset checked in; while another usage has it out, the pair is kept and a later update re-records it.
- **Existing Snipe-IT History**: History already in Snipe-IT (for example checkouts entered by hand before a logbook import) is linked rather than recorded twice.
  - Before recording a checkout, the asset's Snipe-IT activity log is searched for a checkout to the mapped user on the same date (Snipe-IT's server date). A match is linked on the checkout `SyncMetadata` row (`snipeit_log_id`) and nothing is posted.
  - An entry that carries a time of day only matches a checkout at that exact time: the worker sends each checkout's time, so an entry at another time is another usage of the asset that day. Entries at midnight (entered as a date) and entries dated today (Snipe-IT reports no action time for them) match any checkout that day.
  - A checkout the worker posts has its own log entry claimed straight after (`snipeit_log_id`), so a second usage of the asset on the same day cannot link it, even when both are date-only. While another journal's checkout of the asset is being posted and its entry is not yet claimed, a link waits (the event is retried) rather than risk taking that entry.
  - Updating a journal repairs a checkout that was linked to another usage's entry (an entry at another time of day, linked without the worker reading the asset first): once the journal's check-in is recorded and the asset is free in Snipe-IT, the linked pair is released and the journal's own checkout and check-in are recorded. Two date-only usages of one asset and day recorded before posted entries were claimed cannot be told apart and are left as they are.
  - When the checkout was linked, a check-in on the journal's check-in date that was logged after that checkout is linked the same way; otherwise the check-in is posted.
  - A log entry already linked to another of the user's journals is never reused, so two journals using the same asset on the same day each get their own record. Other users' links are ignored: log ids are only unique within a Snipe-IT instance.
  - The search reads the newest 500 entries per asset and action type.
  - A match is claimed on the journal's sync row before anything is recorded, under a per-asset lock, so journals processed at the same time cannot both link one entry.
  - Linking is best-effort: if the activity report cannot be read (the API key lacks permission, the Snipe-IT version has no report, or the response is unexpected), the history is recorded as usual.
- **Adding and removing items**: adding a gear item to a journal records only that item's checkout; removing one returns only that item's asset. Syncing a journal again — a repeated event, an unrelated update or the periodic sweep — writes nothing for a pair already recorded. The periodic sweep works on each unfinished pair on its own, including releasing a pair whose item the journal no longer lists, and never checks out a journal's other items.
- **Failed pushes are retried**: a checkout or check-in that Snipe-IT does not accept is not abandoned.
  - The worker keeps within Snipe-IT's API rate limit, and a request Snipe-IT still rate limits (429) is sent again after a short wait.
  - An event whose push still fails is retried, and a repeated creation finishes a pair whose check-in failed after its checkout was recorded.
  - The periodic sweep retries every pair a push left unfinished: a checkout that failed or whose worker died, and a check-in that is due. It works through each asset's pairs oldest first, so an asset left out by a lost check-in is returned before its next checkout is recorded. It stops an asset for the run at the first failure, so a stuck asset does not hold up the others, and attempts a bounded number of pairs per run; the next run carries on. It also finishes an asset-date restore a check-in kept after it failed.
  - A failure that retrying cannot fix — a check-in date before the checkout, or an asset Snipe-IT refuses or no longer has (403/404) — is recorded as terminal (`error_message` starting `Terminal:`). The sweep skips it; editing the journal retries it.
- **Folding a separate usage journal into its trip**: to move a gear item from its own `GEAR_USAGE` journal onto the trip's journal (as the logbook import's per-item journals are), **delete the separate journal first**, then add the item to the trip with the same dates. A deleted journal's links to Snipe-IT history no longer count, so the trip's pair links the checkout and check-in already recorded and nothing new is written. Adding the item before deleting the separate journal would record the trip's usage a second time.
- **Buffer Dates**:
  - Users can specify a separate start and end date for the gear checkout to allow for buffer (e.g., packing the day before).
  - **Default**: The buffer dates explicitly default to the journal's event dates if not modified by the user.
  - This UI element is conditionally enabled only when the Snipe-IT integration is connected.

---

## Part 5: UI & Dashboard Integration

### Generic Integrations Dashboard

Snipe-IT will be added to the generic integrations dashboard API (`GET /api/integrations`).

- **Capabilities**: `gear_sync`, `maintenance_sync`, `checkout_sync`.
- **Settings Modal**: The Snipe-IT panel will include a settings modal to configure:
  - Instance Base URL.
  - Mapped Snipe-IT User ID.

### Journal Details & External Links

Like Google Calendar and Strava, journals linked to Snipe-IT maintenance or checkouts will display external system links on the detail page, directing the user to the specific asset or maintenance record in their Snipe-IT instance.

- A journal imported from Snipe-IT links to the maintenance record it was imported from (the record its external event link names). A journal a user wrote links to the records its pushes created. An imported journal never shows a push row of its own: that can only be an echo created before imports stopped being pushed back.
- Maintenance links are Snipe-IT links only. The synthetic maintenance calendar is not a Google calendar, so its events are never shown as Google Calendar links. The journal page and the MCP journal tools report the same links.
