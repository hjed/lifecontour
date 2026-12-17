# Home Dashboard Wireframe

**Source of truth:** [Home Dashboard — Claude Design](https://claude.ai/design/p/488fbcbb-4dea-4005-ad0c-56b290e3055e?file=Home+Dashboard.dc.html)
(project `488fbcbb-4dea-4005-ad0c-56b290e3055e`, file `Home Dashboard.dc.html`)
**Specification:** [Home Dashboard & Tasks Product Specification](../product-specifications/home-dashboard-and-tasks-product-specification.md)
**Consumed by:** [Iteration 18: Home Dashboard and Tasks](../tasks/iteration-18-home-dashboard-and-tasks.md)

The wireframe is built against the **real** PMS design system — it imports the synced
`_ds_bundle` (`PMS.Header`, `PMS.DesktopSidebar`, `PMS.Card`, `PMS.Badge`, `PMS.Avatar`,
`PMS.Button`), so what it shows is buildable from `frontend/src/components/ui` and the shared app
chrome as they exist today. See [`frontend/.design-sync/`](../../frontend/.design-sync/NOTES.md) for how
that bundle is published.

![Home dashboard wireframe](home-dashboard-wireframe.png)

> Rendered at 1440 px wide (three-column breakpoint). The screenshot is a convenience copy — the
> Claude Design link above is authoritative, including the interactive states listed under W33.

## How to use this document

Iteration 18 acceptance criteria cite the numbered elements below (**W1**–**W34**) so that "matches the
wireframe" is reviewable without opening a design tool. Every **dashboard** UI-bearing acceptance criterion
references at least one `W` number, and every `W` number is claimed by at least one acceptance criterion.
UI outside the dashboard — the journal task surface, the delete-failure dialog, the history feed — has no
wireframe and is marked "not wireframe-bearing" in the iteration document.

`W` numbers describe **structure, ordering, states and affordances** — not pixel values. Where the
wireframe and the specification disagree, the specification wins and the divergence is recorded under
*Known gaps and divergences* at the end of this document.

## Page frame

| Id | Element | Detail |
|---|---|---|
| **W1** | App chrome | Existing sticky `Header` and fixed `DesktopSidebar`, page content in `main.md:pl-64 > .container.mx-auto.px-4.py-6`. The dashboard adds no new chrome. |
| **W2** | Page header | `h1` **"Today"** plus a muted subtitle carrying the full localised date and a one-line framing sentence — *"Wednesday, 29 July 2026 — your day, what is coming up, and what you said you would do."* Date is the user's local today; the page takes no date parameter. |
| **W3** | Section grid | The three evidence sections sit in one `grid-cols-1 lg:grid-cols-3 items-start gap-4` row beneath the summary. `items-start` means columns size independently — a short Upcoming-dates card does not stretch to match Agenda. Below `lg` the three stack in the order Agenda → Tasks → Upcoming dates. |
| **W4** | Section semantics | Each of the three is a `<section aria-labelledby>` whose `h2` is visually hidden (`sr-only`), with the visible title provided by the card header; each list is a `<ul>` with an `aria-label`. |

## AI daily summary (headline)

| Id | Element | Detail |
|---|---|---|
| **W5** | Summary card | Full-width, visually distinguished from the evidence cards: `bg-primary/5 border-primary/20` with a 1-unit primary accent bar down the left edge. Sits directly under W2, above W3. |
| **W6** | Summary card header | Sparkle icon in a rounded primary-tinted chip, label **"AI Daily Summary"**, and a right-aligned ghost **"Regenerate"** button (`size="sm"`, muted until hover). |
| **W7** | Generated state | The summary text in full, as one or more prose paragraphs (`text-sm leading-relaxed`), not truncated and not clamped. Read-only — no edit affordance anywhere on the card. |
| **W8** | Generating state | A `secondary` **"Generating..."** badge beside the header label, and the body replaced by a single muted line *"Summary is being generated..."*. |
| **W9** | Unavailable state | A single muted line that says so plainly and reassures that the rest of the page still works — *"No summary today — AI summaries are not configured. Everything below still works."* No error styling and no retry banner, though the **Regenerate** control of W6 sits outside all three state branches and therefore persists here. W3 renders normally. |
| **W10** | Key stats footer | In the generated state only: a top-bordered row of four label/value pairs — **Journals**, **Events**, **Contacts**, **Avg Mood** — with uppercase tracked muted labels above the values, and mood shown out of ten (`7.5/10`). Absent in the generating and unavailable states. |

## Agenda

| Id | Element | Detail |
|---|---|---|
| **W11** | Card header | Calendar icon in a filled `bg-chart-1` chip, title **"Agenda"**, description *"Today's schedule in time order, all-day items first."* |
| **W12** | All-day entries | Pinned above all timed entries, with an uppercase muted **"ALL DAY"** marker on the title row in place of a time. |
| **W13** | Timed entries | Below the all-day block, ascending by start time. Time rendered with a clock icon and `tabular-nums` as `HH:MM – HH:MM`, followed by `· <location>` on the same wrapping line when a location is present. |
| **W14** | Entry title | The journal title is a link to the journal detail view, preceded by a calendar glyph and, where the journal has one, a second glyph for the journal's type or calendar. (The sample rows use lucide `cloud` and `activity`; the glyph mapping itself is not specified by the wireframe.) |
| **W15** | Entry tags | Colour-coded `outline` badges in a wrapping row, one per journal tag, using the tag's own colour for border and text. |
| **W16** | Participants | An overlapping avatar stack (`-space-x-2`, ringed in the background colour) of participant initials, with a muted `+N` counter when the stack overflows. Absent when the journal has no participants. |
| **W17** | Type accent | Each entry is a bordered rounded row with a 1-unit coloured accent bar down its left edge, keyed to the journal's type/calendar colour, plus a hover shadow. |
| **W18** | Cancelled entry | Shown, not hidden: whole row at reduced opacity, muted accent bar, title struck through, and a small bold uppercase **CANCELLED** outline badge next to the title. Never presented as if still happening. |
| **W19** | Tomorrow disclosure | A top-bordered full-width toggle row beneath today's list: chevron (right when collapsed, down when expanded), label **"Tomorrow — <weekday>, <d Month>"**, and a right-aligned muted count *"2 events"*. Collapsed by default. |
| **W20** | Tomorrow content | Expands **in place** (no navigation) into a list of entries in exactly the same form as W12–W18. |

## Tasks

| Id | Element | Detail |
|---|---|---|
| **W21** | Card header | Clipboard icon in a filled `bg-chart-2` chip, title **"Tasks"**, description *"Overdue and due in the next seven days, soonest first. Tick them off here."* (ITER21-004 Phase 2; the wireframe drew *"Due in the next seven days, …"* before overdue list tasks joined the card). An underlined *"All lists"* link to `/tasks` follows the title (ITER21-002 Phase 7), 44px tall on phones. |
| **W22** | Task rows | At most five rows — overdue tasks first, oldest first, then everything else by its day, soonest first — each a bordered rounded row with a left accent bar and hover shadow (same row idiom as W17). |
| **W23** | Task text | The task text as a prominent non-link line (`font-medium`). The task itself has no detail route — see the specification's *Where tasks appear*. A task's icon sits before the text and its flag first in the right-hand cluster, as on the list page's task row (ITER21-002 Phase 18; not drawn in the original wireframe). |
| **W24** | Inline done action | An `outline` `size="sm"` **"Done"** button with a check icon on every row, top-right of the text row, wrapping under the text when the column is narrow. Acting on it must not navigate away. |
| **W25** | Due chip | A bordered colour-coded chip carrying a **relative** due label — `Today`, `Tomorrow`, then an absolute short form (`Sat 1 Aug`, `Wed 5 Aug`). The chip colour tracks the row's left accent bar (W22), i.e. the due journal — **not** a proximity scale: in the sample, `Tomorrow` and `Wed 5 Aug` share a colour while the nearer `Sat 1 Aug` differs. Row 5's chip diverges even from its own accent bar, which is sample noise rather than a rule. Every dated row has one, list tasks included; an **overdue** row's chip names its own past day (never "Yesterday") beside a destructive **Overdue** badge, and that row's bar and chip are destructive (ITER21-004 Phase 2, gap 24). |
| **W26** | Due-journal link | Muted text *"Due in "* followed by the due journal's title as an underline-on-hover link to that journal. A task on a list adds, above it, *"On "* followed by the list's name as a link to the list's page (`/tasks/{id}`); a list task with a due date has the *On* line only (ITER21-004 Phase 2). |
| **W27** | Linked contacts | For each linked contact, an avatar plus the contact's full name in muted text. Zero contacts renders nothing (rows 3 and 5 in the wireframe). |
| **W28** | Show more | A centred muted `link`-variant button naming the full count — *"Show all 7 tasks"* — revealing the remainder in place. The wireframe wrote *"Show all 7 due this week"*, which an overdue task makes false (ITER21-004 Phase 2). |
| **W29** | Empty state | Centred in the card body: a check icon and one muted line *"Nothing overdue or due in the next seven days."* (ITER21-004 Phase 2; was *"Nothing due in the next seven days."*). Reads as a good outcome, not an error. |
| **W34** | Surfaced list row | A list surfaced through its associated journal (spec *Tasks card*) takes **one** row of W22, at the place its first task arrived, however many undated tasks it holds: the list's name as a link to `/tasks/{id}`, a muted *"List for ‹journal›"* line with the journal linked and *"· n open"*, and a W25 chip for the day its tasks were placed on, coloured with its bar by the journal. An `outline` **Show** / **Hide** button expands it in place into the first five tasks, each with a checkbox named *"Done: ‹text›"* that ticks it off, then *"‹n› more on the list"* linking the list. It counts against W22's five as one row (ITER21-005 Phase 8; drawn on the design canvas's *Dashboard* artboard, not in this wireframe). |

## Upcoming dates

| Id | Element | Detail |
|---|---|---|
| **W30** | Card header | Star icon in a filled `bg-chart-1` chip, title **"Upcoming dates"**, description *"Important dates for your contacts over the next seven days."* |
| **W31** | Date rows | A bordered row per occurrence, ordered by date ascending: a 10-unit ringed avatar, then the contact name as a link, then a colour-coded `outline` type badge and the full occurrence date (*"Friday 31 July"*), and a right-aligned bordered **"in N days"** chip in `tabular-nums`. The type badge carries the derived extra where the underlying date's precision allows it — `Birthday · turns 35`, `Anniversary · 34 years` — and degrades to the bare type (`Birthday`) when it does not. |
| **W32** | Show more | A centred muted `link`-variant button naming the full count — *"Show all 5 this week"*. |

## Declared interactive states

| Id | Element | Detail |
|---|---|---|
| **W33** | Wireframe state props | The wireframe declares three switchable states, and each is a state the implementation must handle: `summaryState` (`generated` \| `generating` \| `unavailable` → W7/W8/W9), `tomorrowExpanded` (→ W19/W20), and `tasksEmpty` (→ W22 vs W29). |

## Known gaps and divergences

Recorded so implementation does not have to guess. Each is resolved in the iteration document.

1. **Agenda empty state is not depicted.** The specification requires a single line when nothing is
   scheduled. Build it in the idiom of W29.
2. **Upcoming-dates empty state is not depicted.** Same treatment — one line, in the idiom of W29.
3. **Upcoming dates depicts a cap of three** — three rows plus a show-more reading *"Show all 5 this
   week"*, i.e. two occurrences hidden. The specification requires a cap and a show-more but fixes no
   number, so the choice was between three (what the wireframe draws) and five (symmetry with the tasks
   section). **Resolved in ITER18-004 Phase 11: three, as drawn.** Symmetry was declined because **W3**
   already grants the three columns independent heights, so it buys nothing the wireframe did not draw.
   The cap is applied by the card (Phase 12); the payload carries the **whole** window with its total, so
   the show-more reveals the remainder without a second request and can name a count larger than the rows
   on screen. **Applied in ITER18-004 Phase 12**, and the "no second request" half is
   asserted against the request count rather than the DOM: a card that refetched would still look right.
4. **No sidebar entry for the dashboard.** The wireframe's sidebar shows Contacts / Journals /
   Integrations only; "Home" is reachable solely from the header logo link (W1), which is today's
   behaviour. The specification asks for the home page to be reachable from the primary navigation as
   the post-sign-in default, so ITER18-004 adds it — a deliberate addition to the wireframe.
   **Resolved in ITER18-004 Phase 3:** a top-level **Home** link above the collapsible sections, not a
   section of its own — the page is the post-sign-in default and a section that folded away its only
   item could hide it. The header logo link (W1) stays as it is.
5. **No lapsed tasks anywhere on the page.** Deliberate and correct: lapsed tasks leave the dashboard
   silently. The lapsed presentation lives on journal detail views (ITER18-001), not here.
6. **The key-stats footer (W10) is not called out in the specification's dashboard section.** The four
   values it shows are the existing `journal_daily_summaries` counters, so this is additive surfacing
   of data the summary entity already carries, not a new computation.
7. **Sample content is fictional.** Names, journals and dates in the screenshot are illustrative; they
   are not fixtures and must not be copied into tests.
8. **W24 draws only the done action, because the dashboard only ever needs one.** Everything on the
   dashboard is not-done, so completion is the only status move a row there can make. A journal shows
   all three statuses side by side, so ITER18-001 Phase 17 extends the same idiom on the *journal* row
   with a return-to-not-done, an ordinary cancel, and a secondary confirmed delete — an addition to the
   wireframe rather than a divergence from it, since W24's own rules (`outline`, `size="sm"`, icon,
   top-right of the text row, wrapping under it when narrow, never navigating away) are what the whole
   group follows. Two journal-only rules go with it, neither of which the wireframe could have shown:
   a **cancelled** row offers no status action at all, because the service lets a cancelled task out
   only by retargeting; and **delete is never offered on the dashboard**, only where a task is worked
   with in full. The dashboard's own row stays exactly as W24 draws it.
9. **No per-section loading or unavailable states are depicted.** Only the summary declares an unavailable
   variant (W9); the agenda, tasks and upcoming-dates cards are drawn in their populated state (and tasks
   additionally in its empty state, W29). The specification requires independence in both directions — a
   summary failure must not blank the other sections, *and vice versa* — so each section needs a loading
   skeleton and an unavailable state that the wireframe does not show. Build them in the idiom of W9
   (one quiet line) and W29 (centred icon plus line). Likewise, no state prop demonstrates a show-more in
   its expanded form (W28, W32); "reveals the remainder in place" is the specification's requirement, not
   a depicted state. **Resolved in ITER18-004 Phase 16**, which built both in `DashboardSectionPlaceholder`:
   **pending** is a run of three pulsing rows in the shape the section really draws, `aria-busy` with the
   sentence the earlier placeholder line showed kept as visually hidden text — deliberately **not** a live
   region, since four of them mount at once on the page every sign-in lands on; **unavailable** is one
   shared `CloudOff` icon over the section's own sentence, with no retry and no error styling, as W9
   directs. The summary card gets bars in the shape of its prose rather than rows, because W7 is
   paragraphs. The same phase added a per-section error boundary, so a section that *throws* — which no
   status on the wire can express — falls back to that same unavailable card rather than blanking the
   page, and moved focus to the first revealed row when a show-more withdraws, which the wireframe could
   not have shown because it does not depict the expanded form either.
10. **The retarget affordance is journal-only, like delete.** W24 draws one action because everything on
    the dashboard is not-done and future-dated, so the only move a row there can make is completion.
    ITER18-001 Phase 18 adds a fourth control to the *journal* row — a retarget that reads *Resurrect* on
    a lapsed or cancelled task, *Reschedule* on a live one and *Reopen* on a done one — sitting after the
    status actions and before the secondary delete, in the same `outline`/`size="sm"`/icon idiom W24
    establishes. It is journal-only for the same reason delete is (gap 8): the dashboard is where a
    commitment is *reminded of*, not where it is worked with, and a lapsed task — the one this control
    exists for — is deliberately absent from the dashboard altogether (gap 5). The dashboard's own row
    stays exactly as W24 draws it.
11. **Mention links are journal-only, and there is no wireframe surface for them at all.** ITER18-001
    Phase 19 adds two controls the wireframe could not have shown: an *Attach task* button in the journal
    detail view's `Tasks` card header, and a remove on rows in that card's *mentioned* group. Both are
    about a link between a task and **the journal being viewed**, which is a relationship the dashboard
    has no way to express — its rows are not shown in the context of any journal, so there is no "this
    journal" for a mention to attach to or be removed from. The dashboard's own row stays exactly as W24
    draws it, and gains nothing from this phase.
12. **W13's "ascending by start time" is implemented as ascending by start *instant*.** For every
    event that begins and ends within the day the two are the same. They differ for a **multi-day**
    journal running through today, whose clock start belongs to an earlier day: ordering by the clock
    component would interleave it with today's entries at an hour that never happened today, so it is
    ordered by when it actually began and therefore leads the timed block. Recorded here as delivery
    rule 4 requires; settled in ITER18-004 Phase 5a, which pins it with
    `test_it_sorts_by_when_it_began_not_by_when_today_began`. **ITER18-004 Phase 16 adds the clock
    back as a tie-break beneath the instant**, because every event the app itself creates stores the
    picked day's local midnight as its instant — so a whole day of them tied and fell to creation
    order, which is how Phase 7's e2e came to draw a 19:00 dinner above a 09:00 standup. The clock
    only separates entries that already share an instant, so the multi-day rule above is untouched.
13. **W9's cause clause is dropped; its reassurance is kept verbatim.** The wireframe words the
    unavailable line *"No summary today — AI summaries are not configured. Everything below still
    works."*, which names a cause. ITER18-004 Phase 2 ruled that *unavailable* also covers a day that
    simply has **no summary yet** — a summary is not a list, so it has no empty state — and that is the
    ordinary case, not the configured-AI one. A card that blamed configuration would therefore be wrong
    more often than it was right, and it cannot tell the two apart: the wire deliberately does not carry
    the distinction. ITER18-004 Phase 4 renders *"No summary today — everything below still works."* The
    specification wins over the wireframe here (delivery rule 4): it asks only that the dashboard "says
    so quietly in place, and the rest of the page still works", which is the half that survives.
14. **W10's four pairs are a 2×2 block below `sm`.** The wireframe draws "a row of four label/value
    pairs" at its 1440 px render width, and `W` numbers describe structure rather than pixels — but four
    columns inside a card at 375 px is the kind of thing **W3**'s no-horizontal-overflow rule exists to
    prevent, so ITER18-004 Phase 4 renders `grid-cols-2 sm:grid-cols-4`. The row is exactly as drawn from
    `sm` up. Recorded here because it is a layout decision the wireframe could not have shown: it depicts
    one viewport.
15. **The summary card's Regenerate never fires itself — and, since ITER18-005 Phase 8, the card reads
    today's summary on load.** W6 draws the control and W8 draws the
    generating state, but nothing in the wireframe says what happens when a summary reports itself
    generating with nothing generating it — which is today's real behaviour, since no consumer moves a
    journal daily summary out of `pending`. ITER18-004 Phase 4 resolves it by **keeping the control
    enabled inside W8** rather than by having the card post on its own: the specification allows exactly
    two mutations on this page, the inline task action and a *user-requested* regeneration, and the page
    every sign-in lands on must not start a multi-second AI write on load. Making the state honest on
    read belongs to ITER18-005, which owns summary freshness.
    **Revised in ITER18-005 Phase 8.** Still never *fires* a regeneration: the card now *reads* today's
    summary once per mount and anchor day when the first settled read has no prose — `GET /api/journals/daily-summary/{date}`,
    which regenerates a missing, invalidated or stale summary — and reads the dashboard back, with W6's
    control busy while it does. That is the specification's "the summary refreshes on the next load", and
    what makes **W8** honest on read. A summary the card has drawn is also held for the visit, so a task
    ticked off beneath it never turns **W7** into **W8** in place.
16. **W14's second glyph — the journal's type or calendar — is not drawn.** The wireframe shows a
    calendar glyph before every title and, "where the journal has one, a second glyph for the journal's
    type or calendar", while saying the glyph mapping itself is unspecified. The agenda payload carries
    the calendar's *colour* (which W17's accent bar uses) but no journal types, and joining them is a
    payload change that a card phase must not make (ITER18-004 Phase 5b recorded the gap and left the
    decision to Phase 7). ITER18-004 Phase 7 draws the calendar glyph only. Revisitable if a later
    phase adds journal types to the payload — the row is the one place a second glyph would go.
17. **The agenda row shows the event's own wall time, without its zone.** W13 draws `HH:MM – HH:MM` and
    says nothing about which zone. The payload's clock values are in the *event's* zone (Phase 5b), which
    is what the existing calendar views render, so the agenda matches them rather than inventing a second
    convention; a zone label would be new information the wireframe does not draw. Settled in
    ITER18-004 Phase 7.
18. **The participant stack draws three avatars before folding into `+N`.** W16 asks for a `+N` counter
    "when the stack overflows" and fixes no cap. Three keeps a row to one line at 375 px beside its tags,
    and the `+N` names the hidden participants in its accessible label so nothing is lost to assistive
    technology. Settled in ITER18-004 Phase 7.
19. **The two anniversary types are named in full, not shortened to "Anniversary".** W31 writes the type
    badge's derived form as *"Anniversary · 34 years"*, but the sample shows a single anniversary while
    the model has two — `marriage_anniversary` and `work_anniversary` — and this section shows a week of
    several contacts at once. A badge that could mean a wedding or a job says nothing, so ITER18-004
    Phase 12 draws *"Marriage anniversary · 34 years"* and *"Work anniversary · 12 years"*. A **custom**
    date is drawn under the name its owner gave it, never under the word "custom".
20. **The occurrence date carries a comma: "Friday, 31 July".** W31 writes it without one. The app
    already formats exactly this shape in `formatIsoWeekdayDate`, which the agenda's tomorrow disclosure
    (W19) uses, and minting a second formatter differing from the first by one comma is not worth the
    place it could drift. Settled in ITER18-004 Phase 12.
21. **A leap-day occurrence says that it is standing in.** The payload flags a 29 February date observed
    on the 28th (`observed_for_leap_day`) precisely so a surface can account for itself; the wireframe
    could not have drawn a case its sample does not contain. ITER18-004 Phase 12 draws a muted aside
    beside the date rather than letting it read as a quietly wrong day.

22. **The due chip's colour is keyed to the due journal's *id*, because no colour travels.** **W25** says
    the chip's colour tracks the row's accent bar, *i.e.* the due journal, and rules out a proximity scale
    in terms — in the sample, `Tomorrow` and `Wed 5 Aug` share a colour while the nearer `Sat 1 Aug`
    differs. But the tasks section's `due_journal` carries id, title and date and **no colour**: unlike the
    agenda, whose rows are keyed to a real `calendar_color` (**W17**), there is nothing here to key to.
    ITER18-004 Phase 14 derives both the accent bar and the chip from `due_journal.id` over the theme's five
    chart colours, so two tasks due in the same journal read as a pair and tasks due in different journals
    differ — which is what "keyed to the due journal" can mean with the data this section has. *Which*
    colour a journal takes is arbitrary, as W25's own note about row 5 allows; that the same journal keeps
    it is not. The classes are a literal tuple rather than a composed `bg-chart-${n}`, because Tailwind
    emits only the utilities it can find in the source and a composed one draws no bar at all.
23. **The dashboard row offers Done and nothing else, and its accessible name is not the commitment.**
    **W24** draws one button, which ITER18-004 Phase 14 ships as an `outline` `size="sm"` **Done** with a
    check icon, top-right of the text row. Every row's button is therefore named the same thing, so the
    *group* carries `aria-describedby` pointing at the task's text rather than each button being given a
    label long enough to identify it — the arrangement ITER18-001 Phase 17 established on the journal row,
    and the one that keeps a five-row list from reading five sentences aloud. `aria-busy` sits on the group
    for the reason that phase recorded: the optimistic update rewrites the row before the request settles,
    so the pressed control does not survive its own click.

24. **The chip names the day the task was *placed* on, and list tasks are coloured for what they are.**
    The wireframe draws only journal-only tasks, so its chip could read the due journal's date. A list
    task with a due date has no due journal, and a task due in a journal already under way is due
    *today* though the journal started earlier. ITER21-004 Phase 2 therefore keys the chip to the day
    the server placed the task on — the window's first day (`meta.anchor.date`) moved on by `days_away`
    — so one rule covers every row and no clock is consulted. An overdue task, placed on its own past
    date, has a negative `days_away` and an absolute label. The row's colour follows **W25**'s rule
    where there is a due journal to key it to, is neutral where there is none, and is destructive for
    an overdue row whatever it is due in, as the design canvas's *Dashboard* artboard draws it; the
    **Overdue** badge says only *"Overdue"* because the chip beside it already names the day. The
    card's words change with it: **W21**'s description and the list's accessible name take the
    canvas's *"Overdue and due in the next seven days"* / *"Tasks overdue or due in the next seven
    days"*, **W29** reads *"Nothing overdue or due in the next seven days."*, and **W28** names
    *"Show all ‹n› tasks"* rather than the canvas's *"Show 2 more"*, keeping W28's whole-count rule.
    The canvas's header *"All lists"* link to the `/tasks` overview landed with that overview
    (ITER21-002 Phase 7): **W21**'s header carries it after the title, and the unavailable card keeps it.
