# Frontend Design - Lifecontour

This document provides comprehensive frontend design patterns and component guidelines using shadcn/ui.

## Frontend Component Guidelines

### shadcn/ui Component Structure

- Use shadcn/ui components for consistent design system and AI assistant support
- Import components from `@/components/ui/` path with clear structure
- Use Lucide React icons for consistent iconography across the application
- Implement proper TypeScript interfaces for all component props
- Include accessibility attributes (`sr-only`, `aria-label`) for screen readers
- Use Tailwind CSS classes for styling with semantic color tokens
- Implement responsive design with mobile-first approach using Tailwind breakpoints

### The ui/ primitives: shadcn Vega

`components/ui/` holds shadcn's **Vega** style (`components.json` → `radix-vega`):
React 19 function components with `data-slot` attributes, built on the unified
`radix-ui` package. `globals.css` imports `shadcn/tailwind.css`, which supplies the
state variants they style with (`data-checked:`, `data-open:`, ... mapped onto
Radix's `data-state`); without it those classes emit nothing.

Updating or adding a primitive with `pnpm dlx shadcn@latest add <name> --overwrite`:

- **Check what else it rewrote.** Registry dependencies are rewritten too (adding
  `dialog` rewrites `button`), and the CLI adds the `cn` npm package. Revert both.
- **Point `cn` back at `@/lib/utils`.** The CLI writes `import { cn } from "cn"`
  whatever `aliases.utils` says.
- **Keep caller-overridable defaults plain.** Vega keys some sizes off `data-[side=…]:` /
  `data-[size=…]:` selectors. Those outrank a caller's plain class and `cn()` cannot merge
  across variants, so any default a caller overrides (width, height) is chosen in JS instead.
- **Re-apply the local changes**, each documented in place and covered by a test:

| File | Local change | Guarded by |
| --- | --- | --- |
| `button.tsx` | `lg` is 40px; default/icon carry `touch-target` / `touch-target-square`, a coarse-pointer floor in the components layer (so a call site's own `min-h-11` still wins) | `ui/__tests__/button.test.tsx`, `globals-css.test.ts`, `auth/login.spec.ts`, `new-dialog.spec.ts` |
| `select.tsx` | `SelectContent` defaults to `position='popper'` (Vega's `item-aligned` opens over the trigger, where the opening tap picks an option); the `p-1` inset is on the viewport, not `SelectGroup`, since most callers have no group; trigger height is a plain class chosen by `size` | `ui/__tests__/select.test.tsx` |
| `popover.tsx` | content scrolls within `--radix-popover-content-available-height`; `PopoverTitle` is typed as the `div` it renders | `ui/__tests__/popover.test.tsx`, type-check |
| `calendar.tsx` | slot components at module scope (inline ones remount the grid and lose clicks); focus ring on the month/year dropdown wrapper | `ui/__tests__/calendar.test.tsx` |
| `card.tsx` | no `overflow-hidden` (it clipped in-place dropdowns such as `ContactSearchCombobox`); `CardContent` is only the inset, not Vega's `flex flex-col gap-3`; `CardTitle` is an `h3` rendering its children; `CardDescription` a `p` | `components/ui/card.test.tsx`, `contact-relationships.spec.ts` |
| `table.tsx` | `role="table"`, `scope="col"` headers, `TableRowHeader` (`th scope="row"`) | `components/ui/table.test.tsx` |
| `alert-dialog.tsx` | `AlertDialogAction`/`AlertDialogCancel` pass `className` to `Button`, so caller colours replace the variant's | `ui/__tests__/alert-dialog.test.tsx` |
| `dropdown-menu.tsx` | content sizes to its items (no `w-(--radix-dropdown-menu-trigger-width)`); most triggers are icon buttons | `ui/__tests__/dropdown-menu.test.tsx` |
| `sheet.tsx` | each side's position, size and border are plain classes chosen by `side` (not `data-[side=…]:`), so a caller's `w-64` wins | `ui/__tests__/sheet.test.tsx` |
| `input-group.tsx` | jsx-a11y disable on the addon's click-to-focus (pointer convenience) | lint |

Badges are `h-5`; a badge whose text wraps (e.g. `JournalContactBadge`) adds `h-auto`.

### Form Validation Guidelines

- Use React Hook Form with Zod for validation
- Import `zodResolver` for schema integration
- Define Zod schemas with clear error messages
- Use `FormField` components for consistent form structure
- Include `FormLabel`, `FormControl`, and `FormMessage`
- Add `FormDescription` for helpful field guidance
- Use Australian English terminology ("Organisation" not "Company")
- Provide realistic Australian placeholders (0400 000 000)

### Responsive Layout Guidelines

- Use CSS Grid with responsive breakpoints
- Start with single column on mobile (`grid-cols-1`)
- Scale up for larger screens (`sm:grid-cols-2`, `lg:grid-cols-3`)
- Adjust gaps proportionally with screen size
- Use consistent spacing patterns across components

### Tailwind Configuration Guidelines

Tailwind v4 is configured **entirely from CSS**, in `frontend/src/app/globals.css`.
There is no `tailwind.config.js`/`.cjs` — v4 only loads one via an explicit
`@config` directive, and we deliberately do not use it (see #1186).

- **Theme tokens**: define them in the `@theme inline` block. Token values are
  self-contained colours (oklch) consumed as `var(--token)` — **never**
  `hsl(var(--token))`, which is a v3 contract that compiles to an invalid colour
  (see #1178). Light values live in `:root`, dark overrides in `.dark`.
- **Plugins**: register with `@plugin '<pkg>';` (e.g. `@tailwindcss/typography`).
  A v3 `plugins: [...]` array does nothing.
- **Animations**: `animate-in` / `animate-out` and friends come from
  `@import 'tw-animate-css';`. The v3-only `tailwindcss-animate` plugin is not
  compatible with v4.
- **Source detection**: automatic. There is no `content` array to maintain.
- **Use semantic token classes only** (`bg-background`, `text-muted-foreground`,
  `border-border`, `text-destructive`, and the status tokens `text-success`,
  `text-warning`, `text-info` with tints such as `bg-success/10`). Raw palette
  classes (`text-green-600`) ignore both the palette and the mode, and
  `src/__tests__/theme/no-raw-palette-classes.test.ts` fails on them. Don't
  write `dark:` colour overrides either: the tokens already switch. User-chosen
  data colours (calendar/tag hex values) are inline styles and are exempt.
- **`dark:` follows the `.dark` class** next-themes toggles, through shadcn's
  `@custom-variant dark (&:is(.dark *))`, not `prefers-color-scheme`.

#### Colour palettes and mode

Two independent choices meet on `<html>`:

| Choice | Where it lives | How it is applied |
| --- | --- | --- |
| Mode (light / dark / system) | per device: next-themes, localStorage | the `.dark` class |
| Palette (`default`, `emerald`) | the account: `user_settings.theme_palette` | `data-palette` (absent for the default) |

- `PaletteProvider` (`src/lib/theme/`, inside `AuthProvider`) applies the
  account's palette once the settings read lands and mirrors it to
  localStorage. A blocking `<head>` script in the root layout paints that mirror
  before first paint, so a returning visit never flashes the default.
  `AuthProvider` resets the palette whenever no one is signed in.
- Palette blocks follow the default ones: `:root[data-palette='x']`
  (specificity 0,2,0, beating `.dark`) and `:root.dark[data-palette='x']`
  (0,3,0). Both must declare the same variables and override every palette
  colour; the compile test enforces it. Status (`success`/`warning`/`info`) and
  `chart-1..5` are shared across palettes and never overridden: status keeps
  one meaning, and the dashboard uses the charts as distinct categories.
- **Adding a palette:** run `shadcn apply <preset> --only theme` in a scratch
  copy (never in the repo; it overwrites the default blocks and
  `components.json`), copy its `:root`/`.dark` colours minus charts into new
  `[data-palette]` blocks, then add the name to `THEME_PALETTES` /
  `PALETTE_DETAILS` (`src/lib/theme/palettes.ts`) and to the backend
  `ThemePalette` enum. No migration is needed.

A missing `@import` or `@plugin` does **not** fail the build — the affected
utilities just emit no CSS and the UI renders silently unstyled. Utilities the UI
depends on are therefore asserted in
`frontend/src/app/__tests__/globals-css.test.ts`; extend it when adding a plugin.

### Accessibility Guidelines

- Include `aria-label` attributes for screen readers
- Use `sr-only` class for screen reader only content
- Implement proper focus management. The focus rules, and the hooks in
  `frontend/src/hooks/` that implement them:
  - Keep focus rings visible.
  - **A dialog with no trigger returns focus itself.** A controlled Dialog,
    Sheet or AlertDialog with no trigger passes
    `useReturnFocus(open, fallback?)` (`hooks/useReturnFocus.ts`) as its content's
    `onCloseAutoFocus`. Without a trigger Radix leaves focus on `<body>`. The hook
    returns focus to whatever had it as the panel opened, or to `fallback` when that
    opener has left the page (a menu item gone with its menu) or cannot take focus
    (hidden or disabled). If the user clicks or focuses elsewhere while the panel
    animates out, focus is left where they put it.
    A dialog with a trigger needs nothing: Radix returns focus to the trigger.
  - A flow of several dialogs (pick, then resolve, as in the merge dialogs) calls
    the hook once, keyed on any of its steps being open, and passes the same handler
    to every step's content, so focus returns to what started the flow rather than
    to a button in a step that has already closed.
  - A write whose success removes the dialog's opener (a delete confirmation's
    row) resolves only after its refetch, so the opener is gone when the dialog
    closes and focus goes to the fallback.
  - **Move focus only once the read it waits for settles, and not if the user
    has moved on.** `useFocusAfterRead` (`hooks/useFocusAfterRead.ts`) moves
    focus when the read settles (answered, failed or cancelled) and then
    forgets the request. It forgets it too when focus or a pointer goes
    anywhere but the button, and moves focus only from `<body>`.
  - **When the focused row is removed, hand focus to a neighbour.**
    `useRowFocusHandOff` (`hooks/useRowFocusHandOff.ts`) moves it to the next
    row still there, else the last row, else a fallback, and only when focus
    was lost, never when the user moved it.
  - Plans state these targets for each dialog, sheet or popover: see
    [`AGENTS.md`](../../AGENTS.md#frontend-standards) → Frontend Standards,
    _Planning UI work_.
- Ensure keyboard navigation works for all interactive elements
- Use semantic HTML elements and ARIA roles
- Test with screen readers and keyboard-only navigation

### Source Code and Third-Party Notices

- The AGPL §13 source offer is a "Source code" link to `SOURCE_CODE_URL`. A "Third-party notices"
  link sits beside it, pointing to `THIRD_PARTY_NOTICES_PATH`. Both come from `PROJECT_LINKS`
  in `src/lib/constants.ts`.
- They appear on the public login page, so signed-out visitors can reach them, and in the
  signed-in user menu (`components/auth/UserMenu.tsx`). Both open in a new tab with
  `rel="noopener noreferrer"` and a visually hidden "(opens in a new tab)".
- `public/third-party-notices.txt` is generated, not committed:
  - `scripts/third-party-notices.ts` builds it from `pnpm licenses list --prod --json` and each
    package's own licence file. Minified bundles drop licence headers, so this is where those
    notices survive.
  - It runs from the `predev` and `prebuild` scripts, which cover `pnpm dev`, CI's
    `pnpm build` and the Docker image build. Each entry reproduces every licence file the
    package ships (a dual-licensed one has several) and any `NOTICE` files.
  - Only `dependencies` are listed, so **anything the app bundles must be a dependency**, not
    a devDependency. That includes CSS that `globals.css` pulls in with `@import` or `@plugin`.
    `src/__tests__/scripts/bundled-dependencies.test.ts` fails if production source imports an
    undeclared package.
  - `prebuild` fails the build if it cannot generate the file. `predev` passes `--best-effort`
    and only warns, so a dev server whose pnpm store it cannot read still starts.

### Loading State Guidelines

- Use shadcn/ui `Skeleton` component for loading states
- Match skeleton dimensions to actual content layout
- When a tile's layout is known before its data, render the real layout and use a skeleton only for the unknown value, so nothing below it moves when the data arrives
- Provide skeletons for all major content areas
- Use consistent spacing and proportions
- Implement smooth transitions between loading and loaded states

## Component Architecture

### Component Organization

- Organize components by feature/domain
- Use barrel exports for clean imports
- Separate UI components from business logic
- Create reusable compound components
- Follow single responsibility principle

### The New Dialog

The top bar's **New** button (`components/layout/new-dialog/`) opens one dialog for creating any entity. `Header` renders it for signed-in users on every page.

- **One registry.** The dialog lists the entries of `NEW_ENTITY_TYPES` (`registry.ts`), in order, as a `role="group"` "What to create" of `aria-pressed` buttons. Each entry is a `NewEntityType`: an `id` from the `NewEntityId` union, a label, a Lucide icon and a `Panel`. The dialog never names a type itself.
- **Adding a type** is a new `NewEntityId` member, one registry entry, and a panel component taking `NewEntityPanelProps` (`onCreated`, `onCancel`, `onBusyChange`, `shownOnOpen`). The panel owns its form and mutation, and calls `onCreated` only after the create succeeds; the dialog closes on either callback. Context pre-fill (the list or journal being viewed) belongs inside the panel, for example via `usePathname`.
- **Order follows the specification.** Entries are listed as the specification orders them (Task, Journal, Contact), and each opening starts on the first, Task.
- **Focus on open belongs to one panel.** The panel shown as the dialog opens gets `shownOnOpen`; hidden panels never take focus. An entry with `focusesOnOpen: true` (Task) puts the cursor in its own first field, so the dialog prevents Radix's open-autofocus, which would otherwise move it on to the Close button. Without it the dialog keeps its default focus.
- **Input survives switching, not closing.** Every panel stays mounted while the dialog is open, inactive ones `hidden`, so what was typed in one type is still there after switching away and back. Closing the dialog unmounts the panels and discards it; each opening starts on the first type. Each panel's `<section>` is `min-w-0`, because `DialogContent` is a grid and a wide form (the journal's) would otherwise stretch its column past the phone sheet's edge.
- **Escape belongs to an open search popup first.** The panels' searches close their own results on Escape, but Radix's dismissable layer hears the key first, in the capture phase. `NewDialog`'s `onEscapeKeyDown` refuses a press whose target has `aria-haspopup` and `aria-expanded="true"`, so one Escape closes the results and the next closes the dialog. The due-journal picker's list is inline, not a popup, so Escape there closes the dialog.
- **The switch locks while a save runs.** `NewEntityPanelProps` also carries `onBusyChange(busy)`; a panel reports its save starting and settling (`CreateContactForm` from `useCreateContact`'s `isPending`, the Journal panel from `JournalCreateForm`'s `onPendingChange`, which follows react-hook-form's `isSubmitting` and so covers GPX uploads too). While any panel is busy the other switch buttons are `disabled` and a polite sr-only status says so. Without the lock, a save that finished while the user had moved to another type would close the dialog and navigate away, discarding that type's draft.
- **One component at every width.** Below `md` the dialog is a sheet pinned to the top of the screen, full width, with a 44px New trigger, type switch and close button (the panel's own form keeps its usual control sizes); from `md` up it is the centred dialog. The switch is CSS only (mobile-first base classes with `md:` overrides on `DialogContent`), with no JavaScript media query.
- **Panels reuse the page forms.** The Contact panel is `CreateContactForm`, which `/contacts/new` also renders: it runs `useCreateContact`, then on success calls `onCreated` and opens the new contact, but only while it is still mounted: a create that settles after the dialog was closed (or the page left) does not navigate. A failed create leaves the form as it was and the mutation's toast explains why. The Journal panel is `NewJournalPanel` (`components/journals/`), which renders `JournalCreateForm` unchanged. The form runs the create itself (journal, then any GPX tracks) and hands the new id to `onSuccess`, which replaces its own navigation. The panel then calls `onCreated` and opens `/journals/<id>`, again only while still mounted. `/journals/new` renders the form directly and is unaffected. In both panels a create the user abandons by closing the dialog mid-save still creates the entity; it just does not navigate to it.
- **The Task panel asks where the task lives.** `NewTaskPanel` (`components/tasks/`) puts an *On a list | In a journal* `SegmentedSwitch` ("Where does it live?") above two forms, both kept mounted with the inactive one `hidden`. *On a list* is `CreateListTaskForm`; *In a journal* is `CreateTaskForm` with the creating journal as a choice (`creatingJournal: { kind: 'choose' }`).
  - **The default and pre-fill come from the path, worked out at render.** On `/journals/{id}` (`journalIdFromPath`, `lib/viewed-journal.ts`) the destination is *In a journal*, with that journal, titled through `useJournal`, as the creating journal. Everywhere else it is *On a list*, and on `/tasks/{id}` (`taskListIdFromPath`, `lib/task-list-id.ts`) that list is chosen, but only once a **settled** active-lists listing shows it, so an archived list, which refuses creates, is never pre-chosen. A pre-fill that lands after the form mounted is applied only to a field the user has not touched.
  - **The text is shared.** The panel holds it and passes `sharedText` to both forms; each reports its edits and follows the shared value, re-validating only when the field already shows an error, so a stale message clears and a fresh one never appears on the hidden form. The journal page's `CreateTaskDialog` passes nothing and keeps its own text.
  - **The destination switch locks while either form saves.** The panel forwards each form's `onBusyChange` as it arrives, not after a render, so the dialog still hears "busy" before the request leaves.
  - After a create the dialog closes and the user stays where they were.
- **`SegmentedSwitch`** (`components/ui/segmented-switch.tsx`) is the dialog's type switch, extracted: a `role="group"` of `aria-pressed` buttons on a muted track, 44px below `md`, named by `label` or a visible label's id (`labelledBy`). `locked` disables every button but the pressed one. The type switch, the Task destination switch and a list task's due kind all use it.
- `NewDialog` accepts a `types` prop, defaulting to the registry, so tests can drive the shell with several fake types.

### The Mobile Tab Bar

Below `md`, signed-in pages get a fixed bottom tab bar (`components/layout/bottom-tab-bar/`), mounted once in `app/layout.tsx` after `<main>`. The desktop keeps the sidebar. A phone has no sidebar and the header has no menu button: the tab bar, each section's Tags control and the More page are the whole of phone navigation (the hamburger sheet that used to hold the sidebar went in ITER21-003 Phase 10).

- **One registry.** `BOTTOM_TABS` (`tabs.ts`) lists the tabs in bar order: Home, Journals, Tasks, Contacts and More. Each entry is a `BottomTab`: an id, label, icon and `href`, every one a link. A further top-level section, such as notes, is one more entry; More (`/more`) is the overflow.
- **Current section.** `activeTabId(pathname)` names the current section. Its tab gets `aria-current="page"` on the section's own root and `aria-current="true"` on a page inside it, because on a journal's page the tab marks the section, not the page. Home matches `/` only. Every other tab matches its own path or anything under it, so `/journals/42` is Journals but `/journalsx` is nothing. The match is `isInSection` (`lib/is-in-section.ts`), which the sidebar's links share. An entry's optional `alsoCovers` lists pages outside its `href` that only it leads to on a phone: More covers `/settings` and `/integrations`, so they mark More. Any other page marks no tab. The mark is the primary colour, heavier text and an indicator line, so colour is not the only cue.
- **More is a page** (`app/more/`, `components/layout/more/`). `MoreMenu` shows an account card linking to Settings, groups of destinations with no tab of their own and a **Dark theme** switch. A row (`MoreDestination`) is a link or a sheet: Journal tags and Contact tags open the section's own tag sheet in place, through the sheet's `trigger` prop, so a tag is two taps from More. `MoreMenu` takes its groups as a prop; the route (`app/more/more-groups.tsx`) binds the feature sheets, which keeps `MoreMenu` design-system chrome.
- **Light and dark mode have one owner**, `lib/theme/colour-mode.ts`: `setDarkMode` and `toggleDarkMode` set the `.dark` class on `<html>` and save the choice, and `useDarkMode` follows the class (a `MutationObserver` on it), so the header's toggle and More's switch cannot disagree.
- **It never covers the end of a page.** The bar renders an `aria-hidden` in-flow spacer of its own height: 3.5rem of tabs, the 1px top border and the bottom safe area. However long a page is, its last control (a list's add row, the journal editor) can scroll clear of the bar.
- **Safe areas.** The root `viewport` sets `viewportFit: 'cover'`, without which `env(safe-area-inset-*)` is always 0. Every surface that then reaches the screen edge pads for the insets:
  - the tab bar: bottom and sides;
  - the body wrapper (header and main): sides;
  - `DesktopSidebar`, which a phone in landscape can reach at `md`: left and bottom;
  - the New dialog's phone top sheet: every edge, since a long form reaches the bottom.

  Toasts are `top-right`, where sonner applies its own offsets.
- **It steps aside while the user types into the page.** `useTypingOnPage` reports whether a text entry has focus: a text-like `<input>`, a textarea or an editable region such as the journal editor (`isTextEntryElement`, `text-entry.ts`); read-only ones do not count. Focus is what raises a phone's on-screen keyboard, and every browser reports it the same way. A `visualViewport` resize does not, and Playwright's phone emulation never produces one. While a text entry has focus the bar carries the `hidden` attribute.
  - The bar is hidden, not unmounted, and the spacer stays, so the page does not jump.
  - Typing **inside a modal dialog or sheet** (`Dialog`, `Sheet`, `AlertDialog` content) does not count. The modal already covers the bar, and the control that opened it, such as a tag row on the More page, must stay focusable to take focus back when it closes. A popover is not modal and covers nothing, so typing in one does count, even though it also has `role="dialog"`.
  - Some browsers, Firefox among them, fire no `focusout` when the focused element is removed, for example when Escape closes the journal editor or Enter ends a task's inline edit. So while a text entry has focus a `MutationObserver` watches the DOM too, and the bar comes back once focus has gone with the field.
  - **The bar returns only once a press is over.** Tapping a button moves focus off the field at pointer-down, but the click comes at pointer-up. A bar shown in between would sit under the finger and take the click, so it comes back on the task after the press ends. A mouse moves focus at pointer-down; a touch only at the compatibility mousedown sent after pointer-up. Both are tracked. The touch case is proven by RTL only: Chromium's emulated tap hit-tests once and sends every event of the tap to that target, so no E2E can reproduce it.
  - The costs: a hardware keyboard on a narrow window also hides the bar while typing, and on iOS dismissing the keyboard with *Done* leaves focus in the field, so the bar returns only when the field loses focus.
- **Stacking.** The bar is `z-40`: above page content, and below the header, dialogs and sheets (`z-50`).
- **Tabs are real links** in a `<nav aria-label="Main sections">` list. Each target is at least 56px tall with a visible label, and icons are `aria-hidden`.
- **Dev overlays.** The bar takes the bottom edge, so in development the React Query devtools button sits in the page flow (`buttonPosition='relative'`) and Next's dev indicator is off (`devIndicators: false`). Compile and runtime errors still show. Both had sat over the Home and More tabs.

### Section Tags on Phones

Below the desktop breakpoint a section's tag tree is reached from its own page rather than from the sidebar: the Journals page's toolbar and the Contacts page's search row each carry a **Tags** control (`md:hidden`) that opens that section's tag tree in a bottom sheet.

- **One generic sheet.** `TagTreeSheet` (`components/layout/tag-tree/`) takes the namespace's labels, a `TagTreeState` (`loading`, `error` with a retry, or `ready` with the tree), the `TagTreeOptions` the sidebar uses, and a create dialog. `JournalTagsSheet` (`components/journals/`) binds journal tags to it, and `ContactTagsSheet` (`components/contacts/`) binds contact tags; `useTagTreeState` turns either section's tag listing query into the sheet's state. Contact **New tag** creates a root tag, as the desktop sidebar does; a tag is moved through Edit Tag's Parent Tag.
- **Tap to filter.** Each tag links to its list filtered by it (`/journals?tag=<id>`, `/contacts?tag=<id>`), marked `aria-current="page"` when it is the tag being viewed, and choosing one closes the sheet. **New tag** opens the namespace's create dialog over the sheet, which stays open beneath it.
- **Press and hold to manage.** Each row carries the sidebar's own management menu (`JournalTagContextMenu` or the contacts `TagContextMenu`, both bindings of `TagRowContextMenu` in `components/shared/`), so rename, move (Parent Tag), merge and delete use the same Edit Tag dialog as the desktop. Radix's context-menu trigger opens on a 700ms touch press as well as a right-click or the keyboard's context-menu key; the sheet's description says so.
- **Focus comes back.** `TagFormDialog` is controlled, with no `DialogTrigger` for Radix to refocus, so it returns focus to whatever opened it (New tag, Create Tag) through `useReturnFocus`. A dialog opened from a tag's context menu takes `returnFocusTo`, pointing at the tag's row link, as the fallback: the menu item is gone by the time the dialog closes. See [Focus rules](#accessibility-guidelines).
- **Phone fit.** The trigger, the close button, every chevron and link, New tag, both Edit Tag menu items and the tag dialog's actions are at least 44px. The sheet pads for the bottom and side safe areas and scrolls its tree within 85% of the viewport height. A dialog's grid children carry `min-w-0` so a wide row inside (the Edit Tag dialog's Merge row) cannot widen the dialog past a phone.
- **Testing.** `tests/e2e/utils/tags-sheet.ts` opens a section's sheet and presses and holds a tag through Chromium's touch input (`Input.dispatchTouchEvent`), since Playwright's `tap()` lifts at once. While the sheet is open Radix hides the page from the accessibility tree, so the trigger is found by its test id. Each helper takes a `TagsSheetSection` (path, labels, test ids, tags API, and how to create its tags and tagged items), and `mobile-navigation.spec.ts` runs the phone sheet tests once per entry in `TAGS_SHEET_SECTIONS`.

### The Journal Picker

`JournalPicker` (`components/journals/JournalPicker.tsx`) chooses one of the user's journals for an action: a journal's **Set/Change Parent** (`JournalParentSelector`) and a parent's **Add Existing** child (`JournalChildrenList`).

- **One list, two surfaces, switched by CSS.** The shell is `ResponsivePicker` (`components/journals/ResponsivePicker.tsx`): the triggers, the two surfaces, focus and saving. A picker supplies the list as its children, built from `PickerCommand`, `PickerItem` and `PickerMessage`. The results are a cmdk `Command` (`shouldFilter={false}`, since the server filters). From `md` up it sits in a `Popover` under its trigger, with key hints in a footer. Below `md` it sits in a bottom `Sheet` with a fixed `h-[85dvh]`, so the search box stays near the top of the screen and the results stay visible above the on-screen keyboard; its trigger, search box, rows and close button are 44px. Both triggers render and CSS hides one (`{testId}-trigger` from `md` up, `{testId}-sheet-trigger` below), as in the Tasks overview.
- **The results are not clipped.** The old `Popover > JournalSearchCombobox` put an absolutely positioned results card inside the popover, which cut the list off. The `Command` list is in the popover's or sheet's own flow.
- **The search box and the popover are named by the picker's `title`** (cmdk's `label`; `aria-label` on the popover), e.g. "Choose parent journal"; tests and e2e find the search as that combobox.
- **Before anything is typed it offers the 20 most recent journals** under "Recent journals"; a search shows "Results", and "No journals match “…”" quotes the query those results answer.
- **Choosing saves before closing.** `onSelect` returns a promise: the picker closes when it resolves and stays open when it rejects, so the user can try again (the mutation's toast says why). A write conflict closes it too (`closingOnConflict`), since the conflict dialog then holds the change. Rows and triggers are disabled while the save runs. Radix returns focus to the trigger, which stays mounted when a newly chosen parent appears beside it.
- **Search is `useJournalSearch(query, { excludeJournalId, recentWhenBlank })`** in `lib/api/journals.ts`, which `JournalSearchCombobox` shares (without `recentWhenBlank`, so a blank combobox sends nothing). It waits `JOURNAL_SEARCH_DEBOUNCE_MS` (300ms) for typing to pause, reads `GET /api/journals?search=&limit=20` under `journalKeys.list(...)` (so a journal write that refreshes the lists refreshes an open picker), keeps the last results on screen while the next search loads (`keepPreviousData`), reports the query they answer as `searchedFor`, and leaves out the excluded journal (the journal itself, which cannot be its own parent or child). It is not `useSearchJournals`, the journals page's full-text search through `/api/journals/search`.

### The Series Picker

`SeriesPicker` (`components/journals/SeriesPicker.tsx`) chooses one of the user's journal series, in the same `ResponsivePicker` shell.

- **Active series come first.** They are listed under "Active" and then "Inactive", by name within each, and every row has an icon and the word. `is_active` comes from the API; see *Series* in the [journal specification](../journal-system-specification.md#series).
- **The whole list loads when the picker opens, and is filtered in the browser.** It is read again on every open (`staleTime: 0`), because any change to a journal's dates, state or membership can change which series are active. Every typed word must appear in the name, ignoring case. The filter is our own because cmdk's re-sorts groups by score, which could put Inactive above Active.
- **Creating is a row in the list.** With `onCreate`, a typed name that no series has is offered last as **Create “name”**. It waits for the list, since a duplicate could not be recognised before then. A name that belongs to an excluded series shows the caller's `excludedMessage` instead.

### Journals Toolbar on Phones

From `md` up the journals page shows `JournalsDesktopToolbar`. Below `md` it shows `JournalsPhoneToolbar`, one row of 44px controls: the view (`JournalViewMenu`, a `DropdownMenuRadioGroup` named "View: <view>"), **Tags**, the **Filters** chip, and a **More** menu (`journal-more-actions`) holding Jump to date, Export logbook and, when it has items, Review queue (N). Both toolbars render in the one sticky wrapper that owns `toolbarRef`, and CSS shows one. The page title drops to `text-xl` without its description, and the results summary row is hidden; the Filters sheet's Show button carries the count.

- **Menu items open panels whose opener is gone.** Jump to date opens `JumpToDate trigger='none'`, a controlled bottom sheet; the export dialog and review queue take `returnFocusTo`. Each passes it to `useReturnFocus` as the fallback, so focus returns to the More button. The page picks the More button while it is laid out and the Export Logbook button otherwise.
- **`JumpToDate` is a popover or a sheet.** `trigger='button'` is the desktop toolbar's button and popover; `trigger='none'` is the phone's bottom sheet, opened by its owner. Either opens with focus on the day jumped to, or on today.
- **The phone row fits 390px with its widest content** (Agenda, and a count on Filters): the view menu shows only its label, which truncates before the row would scroll sideways. More shows a dot, and says "N to review" in its name, while the review queue has items.
- **Phones keep the search caveat.** With the results summary hidden, a search with tags selected shows its own line saying search covers all tags.
- **The list is denser on phones.** Below `md`, `JournalListItem` drops its card chrome (no radius, ring or shadow) and becomes a divided row: a one-line truncated title, then for an event its times and calendar ("18:00 – 19:00 · Main", or "All day · Main") in place of the date, but only for an event that sits within its day heading's day (`headingDay`). A timed event's times are converted to the zone the heading is read in, the browser's, as the list groups by it; an event that falls outside that day, a multi-day event, and search results and contact journals keep their date, then people, with tags and the content excerpt shown from `md` up only. Each day heading shows its entry count ("3 entries") beside it, outside the `h3` so the heading's name stays the date.

### Journal Filters on Phones

The journals page's search and filters (`JournalFilters`) sit in a sticky aside from `md` up. Below `md` they move into `JournalFiltersSheet`, a bottom `Sheet` opened by the phone toolbar's **Filters** chip (`journal-filters-trigger`). Both render, and CSS hides the aside on phones.

- **The chip counts what narrows the list** (`countActiveJournalFilters` in `lib/journal-filter-count.ts`): each type and tag (the deep-linked `?tag=` included), and a contact, a date range and a calendar once each. A search answers only the types filter, so while searching it counts the search and its types. Its accessible name carries the count ("Filters, 2 active").
- **The sheet holds the search first, then `JournalFilters surface='sheet'`.** Its footer has **Clear all**, which does what the desktop Clear does (search, filters, URL tag and the jumped-to date), and **Show N journals**, which closes the sheet. Only a settled search reports a total; the list pages through a date window, so it reads **Show results**, as it does while loading or after an error. Focus lands on the sheet's title on open and returns to the chip on close.
- **`JournalFilters` is mounted twice, so its ids come from `useId()`.** `surface` picks its test ids (`journal-filters` / `journal-filters-sheet`) and drops its own Clear All Filters button in the sheet, whose footer clears instead. In the sheet its checkbox rows, triggers and contact clear button are 44px, and the tag list is not a nested scroll box.
- **The deep-linked tag's badge stays above the list on phones,** so a tag can be dropped in one tap without opening the sheet.

### Week Time Grid

`CalendarWeekView` is a time grid at every width: an hour gutter and seven day columns covering 00:00–24:00 in a vertical scroll box, with an all-day row above. The pure `layoutWeekGrid(events, weekStart, timeZone)` in `lib/weekGridLayout.ts` decides where everything goes, and the view only draws it.

- **Placement reads one zone, the user's** (`useUserTimezone`, read on every render and passed to `layoutWeekGrid` — never seeded into state). It reads each event's `startAt`/`endAt`, which `toCalendarEvent` builds from the range's day plus `start_time`/`end_time` in the zone the event's row records (`zonedDateTime`); an event recording no zone uses its stored instants. The week fetch (`getWeekFetchRange`) reaches two days before the week and one after: an event's stored bound is midnight in its own zone, up to a day before its clock time, and zones span 26 hours, so an event drawn on Monday can be stored on the Saturday before, and the layout drops what falls outside the week.
- **What becomes a block.** A timed event within one day is a block; one ending exactly at midnight ends at 24:00 on its own day. All-day events, journals that are not events, and timed events that cross midnight are spans in the all-day row, clipped to the week. The row shows two rows of spans; each day's extra spans become a "+N" button that opens Day view on that day.
- **Overlaps sit side by side.** Each run of overlapping blocks is packed into lanes (a block takes the first lane free when it starts), and every block in the run shares the run's lane count. Blocks are packed at a minimum of 30 minutes, the shortest they are drawn.
- **Sizes.** Hours are 36px below `md` and 48px from `md` up (`--hour-height`); blocks, labels and lines are positioned in percentages of the day. The scroll box is `100dvh` less the page chrome below `md`, so it ends above the tab bar, and 40rem from `md` up. It opens with 07:00 just below the top, or the hour of the earliest event when that is earlier. Below 44px, blocks and all-day chips are the one exception to the phone touch-target rule, as in Google Calendar.
- **Creating an event.** Each column is a `group` named by its date and event count, holding a full-size "Add event on <day>" button behind its events, which carries `data-date-key` so quick create returns focus to it. Within a column, events follow the clock in tab order.
- **Getting around.** A 44px **Today** button moves to the week holding the user's today (`zonedCalendarDay`, not the browser's date). Each day header is a button that opens that day in Day view. One clock, ticking on each minute boundary, drives both today's highlight and the line marking the current time on today's column, so both move to the next day together at midnight. Below `md` the week title is compact ("13–19 Apr 2026") so it fits beside the buttons.

### Day View

`CalendarDayView` shows one day at every width, under a strip of its week.

- **Same placement as the week grid.** `layoutDay(events, day, timeZone)` in `lib/weekGridLayout.ts` shares `placeEvent` with `layoutWeekGrid`, so an event is all day or timed, and on the same day, in both views. Day view fetches the widened week (`getWeekFetchRange`), the same query as the week grid, so switching between them reads the cache and the strip can mark each day that has events (`eventCountsByDay`).
- **Title.** The date is a `JumpToDate` with `trigger='title'`: a Popover from `md` up and a bottom Sheet with its own trigger below, switched by CSS (test ids `day-jump-date` and `day-jump-date-sheet`). When a week header or "+N" opens Day view, the page passes `autoFocusTitle` and the visible title takes focus on mount, since the button that opened it has gone.
- **Sections.** "All day" then "Timed", each a labelled `section` of cards linking to the journal: a 56px time column, then the title (one line all day, two lines timed) and the calendar's colour and name. Each card's name carries what only its styling shows: cancelled, needs review.
- **Creating an event.** An "Add event" button after the sections carries `data-date-key`, so quick create returns focus to it.

### State Management

- Use React hooks for local component state management
- Implement custom hooks for shared logic and reusable patterns
- Use Zustand for global state management with simple, AI-friendly patterns
- Use TanStack Query for server state management and API caching
- Use React Hook Form with Zod validation for form state
- Keep state as close to usage as possible for maintainability

### Invalidating After a Mutation

Mutation handlers must refresh the cache through
`invalidateAfterMutation(queryClient, ...filters)`
(`frontend/src/lib/api/invalidate-after-mutation.ts`) rather than calling
`queryClient.invalidateQueries` directly.

- **Why:** `invalidateQueries` only cancels an in-flight request when the query
  *already has data*. A list loading for the first time — a fresh mount, or a new
  query key from a filter change — keeps the request that started before the
  mutation; when it settles, React Query caches its pre-mutation rows, clears
  `isInvalidated` and stamps a fresh `dataUpdatedAt`, so the app-wide five-minute
  `staleTime` suppresses any refetch and the user keeps seeing data they just
  changed ([#1203](https://github.com/hjed/lifecontour/issues/1203)).
  The helper cancels first, which has no such guard.
- **Pass every key set in one call** — `invalidateAfterMutation(queryClient, { queryKey: a }, { queryKey: b })`
  — not one call per key. All the key sets must be cancelled before any of them
  is invalidated, or the later ones stay exposed to the same race.
- Optimistic handlers keep their existing `cancelQueries` in `onMutate`; their
  `onSuccess`/`onSettled` still invalidates through the helper.
- A filter asking for `refetchType: 'none'` cancels only the queries that
  already hold data. Cancelling a first-load query nothing is going to refetch
  would strand its observer on a spinner, so its request is allowed to land.
- Call it fire-and-forget (`void invalidateAfterMutation(...)`) as the old
  `invalidateQueries` calls were; `await` it only where the handler already
  awaited the refresh.

### Contact and Journal Writes

Edits to a contact or a journal — the record itself or any of its rows — are
conditional writes ([API Design → Conditional Writes → Web
client](./api-design.md#web-client)). The exceptions are the writes the backend
does not guard either: deleting or merging a whole contact or journal, contact
relationships and the contact summary, and journal series membership. Those
send no `If-Match` and share no write scope. A new edit hook:

- takes the aggregate's id as its argument (`useAddJournalTag(journalId)`),
  because a mutation's `scope` is a static option;
- spreads `guardedWrite(queryClient, contactAggregate(id), send, describe)`
  (or the journal equivalent), whose `send(variables, ifMatch)` calls a
  request function built on `sendConditional`; `describe` words the change for
  the conflict dialog;
- touches the detail cache only through `versioned-cache.ts`
  (`updateResource`, `storeVersioned`) — never a raw `setQueryData`, which
  would drop the tag;
- reports errors with `toastUnlessConflict`, because a 412 is the conflict
  dialog's to report. A form that submitted the write awaits it through
  `closingOnConflict`, so it closes rather than inviting the same change twice.

### Task Query Keys

`taskKeys` (`frontend/src/lib/api/tasks.ts`) hangs four namespaces off
`['tasks']` as **siblings**, never nesting one inside another:

| Factory | Key | Feeds |
| --- | --- | --- |
| `detail(taskId)` | `['tasks', 'detail', id]` | a single task read whole |
| `journalList(journalId, role?)` | `['tasks', 'journal', id, role \| null]` | a journal's task section |
| `upcomingWindow(days)` | `['tasks', 'upcoming', days]` | the home dashboard's task section — **reserved, with no hook yet**: the listing endpoint landed in ITER18-001 Phase 14, but nothing reads it until the dashboard is built (ITER18-004) |
| `openOnList(listId)`, `completedOnList(listId, limit)` (under `onLists()` / `onList(listId)`) | `['tasks', 'list', id, 'open' \| 'completed', …]` | a list's open tasks and its *Completed* group (ITER21-002) |
| `listsOfJournal(journalId)` (under `onLists()` / `listsOfJournals()`) | `['tasks', 'list', 'of-journal', id]` | a journal's lists, each with its open tasks: the journal page's *Lists* card |

- **The sibling arrangement is the contract**, not an accident of naming: a
  journal's task list and the dashboard's task section must be invalidatable
  independently, and nesting either under the other would silently remove that.
  Two tests assert it in both directions. The `upcoming` namespace was reserved
  before anything read it for exactly that reason — adding a sibling later is the
  change most likely to end up nesting it.
- **A mutation names only the namespaces its change can reach.** Attaching or
  detaching an intermediate ("mentioned") journal leaves `upcoming()` alone —
  that listing selects on the *due* journal, so a mention cannot move a task in
  or out of a forward date window.
- **The role is part of the journal-list key.** A filtered listing narrows
  `link_roles` as well as the rows, so it is a different answer rather than a
  subset of the unfiltered one.
- **A task's history is not under `taskKeys` at all.** `taskHistoryKeys` is
  `['task-history']`, following `journalHistoryKeys` rather than becoming a
  fourth namespace here, and the arrangement that reads as tidy is the wrong
  one. `useUpdateTask.onMutate` cancels and optimistically patches *every* query
  under `taskKeys.all`: a history page underneath it would have its in-flight
  fetch cancelled by a status click — leaving an open feed on "No activity yet"
  with nothing to refetch it — and `patchResource` matches on id alone, so a
  `field_history` row id colliding with a task id would have `status` and `text`
  merged into it. Every journal and contact mutation invalidates `taskKeys.all`
  too, which would discard the history for a change that cannot affect it.
  `refreshTask` names `taskHistoryKeys.list(taskId)` **explicitly**, which is
  the point: a task's own write does make its history stale, and nothing else
  should be able to throw it away by accident. Pinned in both directions by
  `task-cache-freshness.test.ts`.
- **Lists have a root of their own; a list's tasks do not.** A key root is a
  resource type here (`contactKeys`, `journalKeys`, `taskHistoryKeys`), so a
  filter on a root is a statement about one kind of payload. `taskKeys.all` is
  what every task write cancels and patches as task resources, and what every
  journal, contact and timezone write invalidates because those writes change
  embedded task data. A list is a different aggregate, so `taskListKeys`
  (`lib/api/task-list-keys.ts`) is `['task-lists']` and `taskListHistoryKeys`
  is `['task-list-history']`, following `taskHistoryKeys`: under `taskKeys.all`
  a status tick would cancel the sidebar's listing and the task patcher would
  run over list payloads (whose ids share no space with tasks'). A list's
  **tasks** are task resources, so they are the fourth sibling above and a
  status tick patches them like any other surface.
  `taskListKeys.listing({archived})` takes an object so later filters extend
  it.
- **A journal's lists are the exception: list resources under `taskKeys`.**
  Each carries its open tasks whole, so every write that reaches a list's tasks
  must patch and refresh them, and under `onLists()` all of those do already.
  Because list and task ids share no space, the optimistic patch reads the
  resource `type`: a `task-lists` resource is never patched itself, only the
  `open_tasks` inside it. Task reorders and list moves refresh nothing else
  under `onLists()`, so they name `listsOfJournals()` themselves.
- **A journal's refs live in two roots.** A task embeds its journals and a list
  embeds its `associated_journal` (title, first day in the user's zone,
  cancelled), so every journal write that changes them — update, inline field,
  adopt, delete, merge, series merge, review-item auto-merge, and the journal
  type writes (an event's status is type data) — and the timezone write spread `journalRefReaders()` (`lib/api/journal-ref-readers.ts`:
  `taskKeys.all` and `taskListKeys.all`) into their single
  `invalidateAfterMutation` call, so both roots are cancelled before either is
  invalidated. Contact writes still name `taskKeys.all` alone: no list embeds a
  contact.
- **Lists and tasks name each other where one can change the other**, and
  nowhere else:
  - a task write that can move a list's `open_task_count` — a status change, a
    create, a delete, a retarget — invalidates `taskListKeys.listings()`
    beside the journals' due counts; a contact or mention link does not;
  - every task refresh names `taskKeys.onLists()`, because a list's tasks embed
    what any task read does;
  - a list write (rename, icon, archive, unarchive, delete) invalidates
    `taskKeys.all`, the home dashboard and the contact history (`historyKeys`),
    which all embed `task_list {id, name, icon, archived}`, and the list's own
    history. A delete also refreshes task history and journal due counts, and
    *removes* the list's detail and `onList(listId)` rather than refetching
    them into a 404.
  - Rename, icon, archive and unarchive answers are stored as the list's
    detail, never into a listing (only the listing carries `open_task_count`),
    and only after cancelling a detail read already in flight, which would
    otherwise land afterwards and put the old name or archived state back.
    Overlapping writes to one list are sequenced like moves
    (`move-sequence.ts`): only the newest write's answer is stored, and if
    writes overlapped the list is re-read once the last settles, since a
    rename answering after an archive it committed before would otherwise
    store `archived: false` over it. A delete takes part in the same sequence,
    so a write still out when the list is deleted is no longer the newest and
    its late answer cannot recreate the deleted detail.
  - A **refused** delete re-reads the list and its listings, since the refusal
    means it was archived, changed or deleted elsewhere: the detail once,
    whether by the refusal or by the overlapping write that settles last
    (`settleListWrite` answers whether the detail is re-read). It toasts no
    `TASK_LIST_CHANGED` (the caller answers that in place), words
    `TASK_LIST_ARCHIVED` as "This list is archived. Unarchive it to delete
    it." rather than the server's id-naming detail (not "elsewhere": an archive
    from this page can answer while the confirmation is open), and toasts any
    other failure's own message.
- **A list move is optimistic and answered by the new order.**
  `useMoveTaskList` moves the list in the cached active listing at once, then
  takes the answer's order and each list's new `position` — and nothing else,
  since a rename landing while the move was out is newer than its answer —
  with no refetch. Overlapping moves settle together
  (`lib/api/move-sequence.ts`): nothing is decided until the **last** pending
  move settles, and only if that one succeeded *and* is the **newest** is its
  answer taken. If moves overlapped at all, the newest answer is shown and
  then confirmed by a re-read: the order the answers arrived in says nothing
  about the order the server applied the moves in. Anything else — a failure, or an older move settling
  after a newer one — re-reads the listing, because each move's snapshot may
  hold another's unconfirmed order and no snapshot can be trusted to restore;
  a lone failed move puts its order back at once before the re-read lands.
  Pending moves are counted per scope by the helper rather than read from
  `isMutating`, which two answers landing in the same tick would each see as
  "the other is still out". The listing is also re-read when the answer names
  other lists than the cache, when a move's `cancelQueries` cut short a
  refresh already in flight, or when a read started *during* the move is still
  running as it settles: that read may hold the order from before the move,
  so it is cancelled (`cancelReadInFlight`) before the answer is applied, and
  the re-read replaces it. The lists' details are invalidated too, since a
  move renumbers `position`. The helpers in `lib/api/cached-order.ts` move row
  objects and never rebuild them, so a field patched meanwhile survives a
  move, a re-sort and a rollback alike.
- **A list's tasks** (`lib/api/list-tasks.ts`) are read open
  (`useTaskListOpenTasks`, unpaginated, `meta.total`) and completed
  (`useTaskListCompletedTasks`, an infinite query). The *Completed* group pages
  by page **number** from `meta` (`current_page < page_count`), never by
  following `links.next`: the backend builds links as absolute URLs from its own
  base URL, which need not be the browser's origin. Because the group is an
  infinite query under `taskKeys`, the optimistic patch and its rollback walk a
  cached `{ pages: [{ data }] }` as well as `{ data }`. Accepted cost: a status
  tick's `cancelQueries(taskKeys.all)` also cancels an in-flight list read; the
  refresh that follows re-reads an open list, but a cancelled `fetchNextPage` is
  not re-requested.
- **A task reorder is not a task write.** `useReorderListTask` carries
  `TASK_REORDER_KEY`, not `TASK_WRITE_KEY`: it records no history and moves no
  count, so counted as a task write it would hold back a status change's
  refresh (`isLastTaskWrite`) and the dashboard's on-load summary read for the
  length of a drag. It moves the row at once and re-sorts the cached **read
  models** by the answer's ids (the answer is the write shape, without journals
  or contacts), never replacing them. Overlapping reorders on one list settle
  as list moves do (`move-sequence.ts`, scoped per list so one list never
  waits on another): the last to settle takes the answer only if it is also
  the newest, confirming it with a re-read if reorders overlapped, and
  anything else re-reads; a lone failure first puts back only
  the order. A read of the list started mid-drag and still running as the
  reorder settles is cancelled before the answer is applied, then re-read. A 409 `TASK_LIST_CHANGED` re-reads the list without a toast and
  leaves the retry to the caller; the list page answers it with an info toast
  (see *The List Page* → *Reordering*).
  Accepted: a task write's refetch landing mid-reorder shows the server's
  previous order until the reorder's answer re-sorts it. Moving a task onto or
  between lists and taking it off one (`useMoveTaskToList`,
  `useRemoveTaskFromList`) are task writes and refresh both lists, their counts
  and the contact history on settle, so a failure refreshes too. The shared
  collections are refreshed by the last task write standing, as `useUpdateTask`
  does, which also covers a status change that skipped its refresh behind one
  of them; the task's own detail and history and the contact history are
  refreshed whatever else is pending, because the last writer refreshes those
  only for its own task. The removal stores and returns the
  read model, whose `lapsed` says whether the task lapsed on leaving — but
  stores it only while it is the newest write on the task (`taskStoreScope`):
  `useDeleteTask` takes part in the same sequence, so a removal answering after
  the task was deleted cannot recreate its detail.
- **A skipped shared refresh is owed, and the last task write repays it.** A
  task write settling while another is out skips refreshing the shared
  surfaces (`isLastTaskWrite`): the journal listings, upcoming window, list
  reads and counts, dashboard and due counts. `useUpdateTask` and the list
  moves record that as owed (`deferSharedRefresh`), and **every** task write's
  `onSettled` calls `settleTaskWrite`, which repays it once it is the last
  one standing, success or failure. Most task writes refresh only on success,
  so without this a failed write left last would refresh nothing. A creation,
  which `isTaskWrite` does not count, is last only when no task write is
  pending at all.
- **A task write that puts a row on a contact's feed refreshes it.**
  Creating a task with contacts (journal or list), linking or unlinking a
  contact, and moving a task onto, between or off lists name the contact
  history (`historyKeys`, now in `lib/api/contact-history-keys.ts` so the task
  clients can import it without the `contacts.ts` ↔ `tasks.ts` cycle; still
  re-exported from `contacts.ts`). A create with no contacts does not.
- **Icon keys** (`types/task-icons.ts`, `TASK_ICONS`) are copied from the
  backend `TaskIcon` enum, as every mirrored backend enum is; the set is
  add-only.
- **A task update settling behind another task write still refreshes its own
  detail and history.** The shared surfaces are left to the last writer
  (`isLastTaskWrite`), but that writer refreshes only its own task's detail, and
  a due date or due journal is not patched optimistically.
- Task failures throw `TaskApiError`, whose `message` is `errors[0].detail` as
  every other client's is, **plus** the JSON:API `status`, `code` and `meta`
  beside it. Surfaces branch on the code — `TASK_REOPEN_NOT_ACKNOWLEDGED` is a
  confirmation to ask for, not an error to report, and neither `useRetargetTask`
  nor `useUpdateTask` (whose `due_journal_id` is a retarget on a journal-only
  task) raises a toast for it. `TaskUpdateInput` takes `flagged`, `icon`,
  `due_date` and `due_journal_id` beside `text` and `status` — `null` clears,
  absent keeps — and the flag and icon are patched optimistically; a date is
  not, because `overdue` depends on the user's day boundary. List refusals
  (`TASK_LIST_ARCHIVED`, `TASK_LIST_CHANGED`, `TASK_LIST_NOT_FOUND`) use the
  same error, exported from `lib/api/task-lists.ts`.
- **Task mutations opt out of the app-wide `retry: 1`** (`lib/providers.tsx`).
  Creating a task is not idempotent, so a retried `POST` whose first response was
  merely lost records the commitment twice; and a refusal here is often the
  answer rather than a failure, so retrying it delays the confirmation the caller
  should be showing and logs a second refusal for every one the user resolves.
  Reads keep the default retry. Any client that builds product behaviour on a
  mutation's *error* needs the same opt-out.
- A deleted task's detail is **removed** from the cache, not invalidated:
  invalidating would refetch it into a 404, and leaving it would let a later
  `useTask` render a deleted task from cache for the whole `staleTime`.
- Invalidation is **not** delayed behind a `setTimeout`. The write commits in
  the service layer before the response is sent, so there is no read-after-write
  race to wait out (the same reasoning as the journal-tag client, #1204).

### The Journal Task Surface

`JournalTasksSection` (`components/journals/JournalTasksSection.tsx`) renders a
journal's tasks in the three groups the specification names — due, created and
mentioned — with `JournalTaskRow` for each entry. Journals are where a
journal's tasks are worked with; list tasks are worked with on `/tasks` and
`/tasks/[id]` (see *The Tasks Overview* and *The List Page*), and on the page of
the journal their list is linked to (see *The Journal's Lists*).

- **The grouping comes from `meta.groups`, never from `link_roles`.** A task
  holding two roles in the same journal (both anchors, or a due journal it
  already mentioned) appears **once** in `data` — JSON:API forbids the same
  resource twice — and is named in each of its groups. The section indexes
  `data` by id and walks each group's **ordered** id list, so it renders such a
  task under both headings and never re-sorts an order the listing already
  decided server-side.
- **A task on a list names its list.** `TaskListLabel`
  (`components/tasks/TaskListLabel.tsx`) draws *"On ‹list›"* linking
  `/tasks/{id}` (44px tall on phones), the line the dashboard row and the
  contact Activity feed draw too.
- **A task on an archived list is shown, marked and read-only.** The label
  adds an *Archived* badge, and the row does not mount `JournalTaskActions`:
  status, Reschedule, Remove mention, the details panel and Delete are all
  refused by the backend (`TASK_LIST_ARCHIVED`) while the list is archived, so
  none is offered. The flag, icon, status badge and the History disclosure
  stay; the History trigger is 44px tall on phones, as the row's one control.
- **A task on one of the journal's active lists is not repeated here.** The
  *Lists* card above has it, so the section leaves out every task in those
  lists' `open_tasks`, including the ones behind "*n* more open tasks", and says
  "Tasks on a list above are not repeated here." It waits for that read's first
  answer or failure, so a task never shows and then vanishes; if it fails,
  nothing is left out. A later refetch never hides the card, which would close
  its dialogs. A closed task, or one on an archived list, is not on the Lists
  card, so it stays in its groups.
- **Every status is shown, lapsed included.** A lapsed task leaves the dashboard
  silently, and its journals are where the user is meant to meet it again, so
  this listing must never filter one out. Done and cancelled rows are
  de-emphasised (muted, struck through) but never hidden — the stance the
  wireframe takes on cancelled journals.
- **Nothing renders while the listing loads**: most journals hold no tasks, so
  a skeleton would flash on nearly every journal detail view for a section
  usually about to render nothing. An empty group is omitted rather than shown
  as a heading with nothing under it. A listing that has *loaded* and found
  nothing still renders the card, with one line saying so — narrowed from the
  original "nothing renders when there is nothing to show" when the card gained
  an affordance of its own, because the journal most likely to want *attach an
  existing task* is exactly the one with no tasks on it yet.
- **A failed listing is the one case that does render.** One quiet line, because
  hiding the section on error is indistinguishable from "this journal has no
  tasks" — a journal whose lapsed tasks failed to load would read as clean,
  which is the outcome the lapsed design exists to prevent. It carries the
  **create** affordance but not the **attach** one, and the difference is the
  rule rather than an inconsistency: attach needs the set of tasks already
  linked here and reads it from this listing, and create needs nothing from it.
- **Lapse wording lives in `lib/task-display.ts`, not in the components.** The
  backend ships `LapseReason` as structured data so surfaces can word it
  differently, and the specification requires a journal to make clear that a
  task lapsed because its due journal was *cancelled* rather than because the
  date went by. `lapseWording` keeps the two distinguishable, and pure so a test
  can assert it without rendering.
- **Icon and flag.** A task's icon is drawn before its text with
  `TaskIconMarker` (the glyph hidden, its name — *“Tent icon”* — as visually
  hidden text) and its flag as `TaskFlagMarker`, first in the right-hand badge
  cluster — the same parts and places as `TaskRow` and the dashboard row, so a
  task looks alike on every surface. The id the action group is described by
  stays on the bare text, so neither is read as part of the commitment. The
  row shows them only: they are edited in the task details panel
  (ITER21-002 Phase 15), which the row's actions open.
- **Why this is not `TaskRow`.** The canvas draws two row idioms: a journal's
  own tasks, like the dashboard's, are the bordered card row with an accent
  bar and an outline *Done* (W22–W24), while tasks inside a list are the
  divider-list *Task row*. This row also carries what `TaskRow` has no place
  for — the status and lapse badges, the reschedule, detach and delete
  actions, the history disclosure — and holds journal-only tasks, which
  `TaskRow`'s type refuses. A journal's associated lists render their tasks
  with `TaskRow` in the Lists card (ITER21-005 Phase 6), and those tasks leave
  the groups here. Merging the two into one component with card and list
  variants was considered and deferred (ITER21-002 Phase 18).
- **The row's left accent bar diverges from wireframe W22**, which keys it to
  the due journal's type/calendar colour: a task's journal references carry only
  id, title, date and cancelled, so the bar is keyed to whether the commitment
  is still live. Revisit if the read model ever carries a colour.
- **A task may hold no journal, or only one.** A task on a list has a nullable
  `creating_journal`/`due_journal` (and their ids), and still reaches a
  journal's listing through the role it does hold. Its row names no due journal
  it does not have, and shows no lapsed marker because the payload's `lapsed`
  is always `false` for a list task (the server's rule, not a client guard);
  the attach picker describes it by its status alone. Readers narrow on `null`
  rather than asserting, so a list task can never crash the page.
- **A list task past its date is overdue, never lapsed.** The row shows a
  `destructive` badge reading `Overdue · 13 Nov` (`overdueWording` in
  `lib/task-display.ts`), naming `due_date` or else the due journal's date, and
  the accent bar turns `bg-destructive` as it does for a lapsed row. Whether a
  task is overdue is the read's `overdue` field and is never re-derived in the
  browser: the multi-day and cancelled-journal rules need the user's timezone
  and the journal's range, which the server already applied. The badge shows
  only while the task is not done, so a stale payload cannot mark a settled
  task overdue.
- Accessibility: each group is a `<section aria-labelledby>` with an `h4` and a
  list, under the card's own `h3`, so a group is announced by name with its item
  count rather than as a flat run of text.

#### The task's own change history

A task has no route, so ITER18-003 Phase 8 made its history a task-scoped read
and Phase 9 renders it here: a disclosure on `JournalTaskRow` that expands into
`TaskActivityFeed` (`components/tasks/TaskActivityFeed.tsx`).

A second surface opens the same feed from the task details panel (ITER21-002
Phase 17): the footer's *History* button, left of Cancel task, opens
`TaskHistoryDialog` over the panel. It is the shared `HistoryDialog` frame,
titled *History: {text}*, with the feed headerless inside it; the list page's
*List actions* › History opens a list's feed in the same frame. The dialog
mounts the feed only while it is open, leaves the panel and its unsaved edits
underneath, and Radix returns focus to History when it closes. The journal
row keeps its disclosure.

- **It is the shared feed, not a bespoke list.** `TaskActivityFeed` is a thin
  wrapper over `components/history/ActivityFeed` supplying `useTaskHistory`,
  mirroring the contact and journal wrappers, so all three surfaces share one
  layout, one set of provenance icons and one pagination behaviour — which is
  what the activity-history specification asks for.
- **The row does not mount the feed until it is opened**, rather than mounting
  it with a disabled query: a journal can hold many tasks, and a flag would
  leave a hidden card and empty state in the DOM on every row to achieve less.
- **It is the row's last child, and the feed renders no heading.** Both follow
  from where it sits. Putting it above the contacts would push the people a
  commitment involves below an activity card when it opened, against the
  specification's "show the contact on the task wherever it is displayed"; and
  the journal page already has an "Activity" `h3`, so a feed header per open row
  would be a run of identically-named headings inside a list. `ActivityFeed`
  therefore takes `title`, and `null` suppresses the header.
- Accessibility: the trigger is a real button carrying `aria-expanded` and
  `aria-controls`, and its accessible name **names the commitment** — every
  row's would otherwise be "Show history", which is what a screen-reader user
  hears tabbing through a journal's tasks. The panel is a `role="region"`
  labelled by that trigger, which is what replaces the heading it no longer
  renders.
- **Entries are inert.** Nothing inside the feed is actionable on either surface
  it appears on; the only button is the provenance icon, which carries the
  tooltip. That is a product rule, not a styling choice — the specification's
  *Where tasks appear* allows two working surfaces and says a record of the past
  is not a third.

#### Wording a history entry

`taskEntryDescription` (`lib/history-display.ts`) words a task's history rows,
falling through to the generic wording for everything it has nothing better to
say about. It is a pure function for the reason `lapseWording` is: what an entry
says is a product rule a test should be able to assert without rendering.

- **It is gated on `entity_type`, never on the field name alone.** The marker
  vocabulary is shared: a journal writes `__created__`, and a contact records
  its own creation as `field_name="status"` carrying `"created"`. Wording by
  field name would relabel other domains' rows — the contact one silently.
- **The same row reads differently on each feed it can appear on.** A task's
  contact membership is projected once, onto the task, and read from both ends:
  *Linked a contact* on the task's own history, *Linked to a task* on the
  person's. `ActivityFeed` therefore passes its `entity` down to `ActivityItem`.
- **No entry names an id the reader cannot use.** A retarget's values are
  journal ids and a contact-link row's values are the contact's own id, so both
  are worded without them. What a contact-feed entry names instead is the
  **task**, from `entity_label` on the row — *Linked to a task: "Return the
  borrowed harness"* — falling back to the unnamed wording while projection
  catches up, because an absent name is not the same as a task without one. The
  label is not repeated on a task's own feed, where the reader is looking at the
  task.
- **A contact-feed entry for a list task names its list.** The contact history
  endpoint stamps `task_list` (the list the task is on *now*) on task rows, and
  `ActivityItem` draws it with `TaskListLabel` — *On "Packing"* linking
  `/tasks/{id}`, with an *Archived* badge when the list is archived. It is the
  record's one link: the spec's "links to where the task can be acted on". The
  entry stays read-only; every older entry about the same task carries the same
  current list.
- **A list's own rows have their own wording and icon.** `taskListEntry`
  (same module), gated on `entity_type === 'task_list'`, returns the
  description and the kind of icon (`ActivityKind`) together, and `ActivityItem`
  uses both ahead of the generic path. The generic path judges a row by which
  side is empty, so it would read and draw an archive (`archived_at` gaining an
  instant) as a creation and an unarchive as a deletion. A list's rows read
  *List created: “Packing”*, *Renamed from “…” to “…”*, *Icon set to Tent* /
  *changed from Tent to Luggage* / *cleared*, *Archived*, *Unarchived*, and
  *Linked to a journal* / *to a different journal* / *Unlinked from its
  journal* — without the journal's id, as on a task's own rows. Only the
  creation is drawn as one; every later row is a change. A row it has no
  wording for falls through to the generic path. The feed's empty state calls
  it a *list*.

#### Inline status actions

`JournalTaskActions` (`components/journals/JournalTaskActions.tsx`) carries the
row's done / return-to-not-done / cancel buttons and its confirmed delete. It is
a component of its own rather than markup inside `JournalTaskRow` because it
holds mutations and an offer table, while the row is a pure rendering of the
listing's payload.

- **What a row offers is a table, not a condition**, and it lives in
  `lib/task-display.ts` beside the lapse wording: `statusActions(status,
  { onList })` returns `done + cancel` for a not-done task, `not-done + cancel`
  for a done one, and, for a journal-only task, **nothing at all for a
  cancelled one**. That last entry is the rule the journal-only table exists to
  state — the service gives a cancelled **journal-only**
  task exactly one exit, retargeting onto a new future journal, and refuses
  `cancelled → done` and `cancelled → not done` alike, so either button could do
  nothing but draw a 409. A test guards the table against drifting from that
  matrix. **A task on a list is never refused**: the API reopens a done or
  cancelled list task directly, so the list table offers a cancelled one
  `not-done + done`. `onList` is required, as it is in the service's own
  transition rule, so no caller gets the journal-only answer by omission. The
  delete confirmation's advice follows suit (`deleteTaskDescription`): a list
  task "stays on its list, and can be set back to not done", where a
  journal-only one is reopened by a new due journal. A **lapsed**
  task is still not done and keeps the full offer: lapsing is a marker on a live
  commitment, never a disabled state.
- **Cancel is the ordinary action and delete is the exception**, which the
  specification states twice. Delete is last, icon-only, `ghost` and
  `text-muted-foreground` — never a `destructive` button sitting beside the
  ordinary ones — and is gated by an `AlertDialog` whose body says what
  cancelling would keep instead.
- **The task details panel opens from the group**, just before delete: the
  `TaskDetailsSheet` trigger (see *The Task Details Panel*), held with the
  rest by `disabled={writing}`. It is how flag and icon are edited from the
  journal page.
- **The optimistic update belongs to `useUpdateTask`, not to the component.**
  `onMutate` cancels `taskKeys.all`, snapshots it with `getQueriesData` and
  patches it with `setQueriesData`; `onError` restores every snapshot;
  `onSettled` invalidates through `invalidateAfterMutation`. Keeping it in the
  hook is what lets the retarget dialog and the dashboard inherit it, and it is
  the shape this document already sanctions under *Invalidating After a
  Mutation*.
- **The patch is shape-aware because the attributes are embedded in two
  shapes** — the single-resource detail read and the array-shaped journal
  listing and upcoming window. Patching one and not the other would leave a
  namespace showing the status the user just changed.
- **Leaving `not_done` clears `lapsed`/`lapse_reason` and `overdue`;
  returning to it does not.** Lapse is derived from "still not done and the due journal is no longer
  ahead of it", so a task that has just been ticked off cannot be lapsed and its
  marker must go at once — otherwise completing a lapsed task leaves it reading
  `Done · Lapsed` until the refetch. The reverse is not knowable client-side, as
  it needs the day boundary in the user's timezone, so it is left to the
  invalidation a beat later.
- **The toast is the announcement.** `useUpdateTask` words its success message
  from what changed — "Task marked done" / "Task returned to not done" / "Task
  cancelled", from `statusChangeWording` — rather than the generic "Task updated
  successfully", which a text-only update still uses. Sonner's `Toaster` is
  already a polite live region, so a second `role="status"` node on the row
  would make a screen reader say the same thing twice.
- **`aria-busy` sits on the group, not on the button that was pressed.** The
  optimistic patch rewrites the cached status before the request settles, so the
  listing rerenders and the row comes back offering the *new* status's actions —
  press *Done* and a moment later the screen shows *Not done* and *Cancel*. A
  busy flag matched to the pending action is then false on everything visible.
  The group is what is mid-write, and the group is what says so.
- **The in-flight guard is scoped to the task, not to the hook instance.**
  `useTaskWriteInFlight(taskId)` reads the mutation cache through
  `useMutationState`, because a journal renders a task holding two roles **once
  per group** — one commitment, two `JournalTaskActions`, two independent
  mutations. A guard reading its own `isPending` locks only the copy that was
  clicked; the optimistic patch then rerenders the twin offering the opposite
  move, one click from racing the write already in flight. Any surface showing
  that task locks with it, which is also what should happen when a retarget is
  open elsewhere on the page.
- **The rollback is per task *and* per cache entry.** Per task, because two rows
  share a cache entry and restoring the whole entry would undo a row the user
  had just ticked because an unrelated one failed. Per entry, because the detail
  read and the journal listing are fetched independently and can legitimately
  disagree — writing one entry's captured value into all of them would replace a
  fresher cached value with a staler one. Both were got wrong once, in the same
  six lines, in opposite directions: a rollback coarser than the thing it undoes.
- Accessibility: real buttons, so keyboard reach is structural; each accessible
  name **contains** its visible label (WCAG 2.5.3 — "Done" inside "Mark done");
  every action is disabled while any write against that task is in flight; and
  the group is `role="group"`
  `aria-describedby` the row's task text, because every row's buttons are named
  the same and the text is what tells them apart.

#### Retarget and resurrect

`RetargetTaskDialog` (`components/journals/RetargetTaskDialog.tsx`) is one
dialog doing four things, because the specification treats them as four
different acts against one endpoint: extending a deadline, meeting a **lapsed**
commitment again, bringing a **cancelled** one back — a journal-only task's
only exit, since the service refuses both status calls out of cancelled for it
(a list task is reopened by its status instead) — and reopening a **done**
task, which the UI must warn about before it happens. The trigger's label, the
heading and the explanation are chosen per case by `retargetAction(status,
lapsed, onList)` in `lib/task-display.ts`: **Resurrect**, **Reschedule**,
**Reopen** — and, for a task on a list in any status, a **Reschedule** that
says it keeps its status, since a list task's due journal is a plain date.

- **The retarget affordance is not in the status offer table**, and that is a
  statement rather than an oversight. `statusActions` is the *transitions* a row
  offers; a retarget writes a journal link, forces the status to *not done*
  whatever it was, and is refused on grounds the status matrix knows nothing
  about. It is offered in **every** status, including cancelled, where it is the
  only thing on the row besides delete. `canRetarget` in `lib/task-display.ts`
  offers it to a journal-only task holding **both** journals, and to a task on
  a list that has a due journal to move from; a list task with none is given
  one through the task’s own edit (`PATCH`), not from a journal page where it is only
  mentioned. A list task's move never reopens it, so the server never asks for
  the confirmation below.
- **Journal task action buttons are at least 44px square on a phone**
  (`max-sm:*:min-h-11 max-sm:*:min-w-11` on the action group, so the retarget
  and detach controls, which render their own buttons, are held to it too).
  Desktop keeps the compact `size='sm'` row.
- **The reopen confirmation is the server's refusal, not a client-side
  prediction.** A done task's retarget is sent *without* the acknowledgement,
  refused with `TASK_REOPEN_NOT_ACKNOWLEDGED` — a 409 that writes nothing, and
  which `useRetargetTask` deliberately does not toast — and only then confirmed
  and re-sent with `acknowledge_reopen: true`. Predicting it in the browser
  would be a second copy of the service's rule, free to drift; worse, it would
  sit *ahead* of the future-date check, so a done task retargeted onto a past
  journal would be asked to confirm a request that was never going to succeed.
  The service checks the acknowledgement **last** for exactly that reason, and
  Phase 8 pins that ordering at both of its surfaces.
- **A rejected journal lands on the field, and the toast stays.**
  `TASK_DUE_JOURNAL_NOT_FUTURE` is mapped through `form.setError` onto the
  due-journal field and focus returns to it, which is what the criterion asks
  for. The toast the hook already raises is *not* suppressed: Phase 15 asserts
  that every retarget failure but the acknowledgement toasts, "so the exception
  cannot widen by accident", and a user who has scrolled away from the field
  would otherwise get no report at all. The criterion says "rather than as a
  toast-**only** failure", which this satisfies by adding rather than replacing.
- **Focus is moved in an effect, not in the handler that causes the move.** The
  moments that decide where focus belongs — the reopen gate appearing, the gate
  being declined — swap which half of the dialog is mounted, so a `focus()` call
  inside the click handler reaches for an element React has not rendered yet.
  This was found by a failing test, not by reading. Focus **on open** is
  `DialogContent`'s `onOpenAutoFocus` rather than the effect: Radix's default
  lands on the first tabbable node, which happens to be the search box today,
  and saying so explicitly stops a control added above the picker from moving
  focus silently — and stops Radix and the effect racing for the same element.
- **Nothing moves while the write is in flight, and the dialog will not close
  over it.** The picker is disabled and Cancel and Escape are refused until the
  request settles. Both matter for the same reason: the request has already
  left. A selection that changed mid-flight would put the server's rejection
  against a journal the request never named — and would let the reopen
  confirmation, which reads the current choice, describe a refusal that was
  about a different journal. A dialog that vanished on Cancel and then toasted
  *"Task moved"* a second later would report the opposite of what the user had
  just asked for. **Aborting the request instead was considered and rejected**:
  a `POST` that has reached the server may already have committed, so
  cancelling it client-side would make the UI's claim less true rather than
  more. The success path closes directly rather than through the guard, since
  there is nothing left to protect and `isPending` may not have settled in that
  closure.
- **The in-flight guard is not read twice.** `JournalTaskActions` already
  computes it from the mutation cache and passes it as `disabled`; the dialog
  gates its submit on that plus its own `isPending`, rather than opening a
  second `useMutationState` subscription per row saying the same thing.
- The picker is not wrapped in `FormControl`. That clones `id`,
  `aria-describedby` and `aria-invalid` onto the child's **root** element, which
  here is the picker's container rather than its input; the three are passed to
  the input explicitly instead, which is what the picker's props exist for.

#### The future-journal picker

`FutureJournalPicker` (`components/journals/FutureJournalPicker.tsx`) is what
makes the fifth invariant workable: a due journal must be an **existing**
journal dated after today, so there is no bare date picker anywhere and nothing
creates a journal as a side effect of holding a task. It is deliberately narrow,
which is what lets the retarget dialog and the create-a-task form mount the same
component unchanged.

- **The ordering is assembled in the browser because the endpoint cannot be
  asked for it, and the naive way round is worse than no ordering at all.** `GET
  /api/journals` answers `ORDER BY event_date_range_start DESC` and takes no
  `sort` parameter, so within any window the *nearest* journals sort **last** —
  and a first page of 100 is the hundred furthest away, dropping exactly the
  ones a picker exists for. **Bounding the window does not fix that**: it caps
  how far the far end reaches while the end that gets cut is still the near one,
  and an ordinary calendar-synced user fills ninety days with more than a
  hundred journals. `fetchNearestFutureJournals` therefore reads `page_count`
  off the response and fetches the **last** page — one extra round trip, only
  for a listing that overflows one — taking the page before it as well when the
  last page is short, or a total just past a page boundary would offer two
  journals where a hundred exist. The window is still bounded, but for a
  different reason: ninety days is what an unsearched picker should *offer*, and
  a search drops the far bound because one that could not reach past ninety days
  would be worse than no search. **A `sort` parameter on the journal list would
  retire all of this**, and is the change worth making if this grows again.
- **The far bound is asked for a day wide.** `end_date` is a bare date and the
  backend reads a bare date as the end of that day in **UTC**, so for a user
  behind UTC the later hours of their own day-90 fall past the cutoff and would
  be dropped from a window advertised as ninety days. The largest offset in use
  is UTC-12, so one day covers every zone, and overshooting the far edge costs
  nothing — nothing downstream trims by it.
- **`start_date` is today, not tomorrow.** It drives
  `event_date_range_end >= :start_date`, so it is generous by construction — a
  journal already under way still matches — and asking for tomorrow would risk
  dropping a journal starting at local midnight in a zone ahead of UTC, whose
  stored instant still reads as today. The strictly-after rule —
  `option.date > today`, mirroring `is_future_dated` — is applied client-side
  where the zone is known.
- **The zone is the user's *configured* one**, read through `useUserSettings`,
  with the localStorage value the settings UI caches standing in while that read
  is in flight. The two can still disagree with the backend, which is why the
  field-level rejection above is the authority and this is only the convenience
  that keeps a doomed choice off the screen.
- **Two kinds of journal are shown and cannot be chosen**, both for reasons the
  server will not supply, and both stated by one `refusalFor` table so the rule
  is in one place. A **cancelled** journal satisfies the write rule — only the
  date is checked — yet a task made due in one is lapsed the instant it is read
  back (`DUE_JOURNAL_CANCELLED`): a resurrection that resurrects nothing. The
  journal the task is **already due in** is worse: `retarget_due_journal` treats
  naming it as a *no-op*, validating nothing, writing nothing and asking for no
  reopen acknowledgement — so a **done** task retargeted onto its own due
  journal answers 200, stays done, and would be reported as moved with the
  confirmation never shown. Hiding either would send the user hunting for a
  journal they can see on every other surface, so both are rendered with a
  marker, `aria-disabled`, and one line saying why.
- **The search is by title, not by date, and the wording says so.** The
  specification asks for "search across future journals by title and date", but
  the listing endpoint's filter is
  `(j.title ILIKE :search OR j.content ILIKE :search)` — it does not touch
  either event-date column, so a date query cannot match. Matching dates against
  the *loaded* window client-side was considered and rejected: it would leave
  one control searching everything by title and only ninety days by date, which
  fails silently at exactly the range a date search is for. Advertising only
  what works is the honest half; extending the endpoint is a follow-up beside
  the `sort` parameter it would sit next to.
- **A failed read offers nothing, rather than the last list that worked.**
  `keepPreviousData` holds the previous key's `data` across a search, so a
  failed refetch arrives with `data` populated *and* `isError` set. Without
  clearing the options the picker would say the journals could not be loaded
  while still offering a usable list from a search the user had moved on from,
  with `aria-expanded` claiming a listbox that contradicts the message beside
  it.
- **`JournalSearchCombobox` was not extended.** It searches *all* journals,
  shows nothing until typed into, and has no date filter, and the merge dialog
  and the parent-journal field depend on all three. Four new branches under two
  existing consumers is a worse trade than one narrow component.
- **The previous list stays on screen while a search loads** — every debounced
  keystroke is a new query key, and without `keepPreviousData` the options are
  replaced by a loading line on each letter, which is the one thing a
  search-as-you-type control must not do.
- The list is **inline rather than a popover**, and populated before the user
  types. The common case is a journal already planned for next week, and a
  combobox revealing nothing until searched makes that the hardest case. Being
  inline also leaves `Escape` to the dialog, where a keyboard user expects it.
- Accessibility: a WAI-ARIA combobox — `role="combobox"` with `aria-expanded`,
  `aria-controls` and `aria-activedescendant`, over a `role="listbox"` whose
  options carry `aria-selected` and, when refused, `aria-disabled`. Arrow keys
  move the active option (landing on a refused one so it is announced, while
  `Enter` declines to take it), the result count is announced through a polite
  live region, and the chosen option carries a check glyph as well as a
  background so the choice is not made by colour alone (WCAG 1.4.1).
  **`aria-expanded` follows whether the listbox actually holds anything**: it is
  hidden while empty, loading or failed, and a combobox claiming to be expanded
  would be pointing assistive technology at an element that is not displayed.
- **An empty window offers to create a journal**, which is the specification's
  "say so plainly and offer to create one, rather than presenting an empty
  picker". It lives in the picker so both dialogs have it — the retarget dialog
  was a dead end here until it landed — and it appears only where it is the
  honest answer: with nothing in the window and **no search** narrowing it,
  because an empty search says something about the search rather than about the
  user's calendar, and never while the listing is loading or has failed. The
  wording keeps saying the journals are not in the next ninety days and keeps
  offering search for a later one; the offer is added, not substituted.
- **"No search" means the live query *and* the debounced one.** The two
  disagree for the length of the debounce in each direction, and a gate reading
  either alone is wrong in one of them: keyed to the debounced term, the offer
  goes on being shown to somebody who has just started searching for the very
  journal it is offering to create; keyed to the live query, it reappears
  beside "No future journals match …" the moment the box is cleared, while the
  results on screen are still the search's. The *message* stays keyed to the
  debounced term, because its subject is what the last completed read found
  rather than what the user is doing — keying it to the live query would have
  it name a result nothing has fetched yet.
- **The offer opens in a new tab, and the label says so.** This control sits
  inside dialogs that are mid-write, so navigating away in place would throw
  away the task being composed and land the user on the journal they had just
  made rather than back on the one they were writing in — with no route back to
  finish. In a new tab the dialog survives, and returning re-reads this list.
  A link that opens a tab without saying so is its own small betrayal, so the
  label carries it.
- **`useFutureJournals` asks for `refetchOnWindowFocus: 'always'`, and that is
  what makes the new tab a recovery rather than a dead end.** The app-wide
  default is `true`, which refetches only queries React Query considers
  *stale*, and this one has a five-minute `staleTime`; a journal created in
  another tab cannot invalidate this tab's cache. Without the opt-out, a user
  who took the offer, made the journal and came back inside five minutes would
  find the picker still empty and the submit still disabled, having done
  exactly what they were asked. It costs one listing request per refocus, and
  only while a picker is mounted — which is only while one of the two dialogs
  is open.
- **`DueJournalFormField`, exported from the same module**, is the picker wired
  to a react-hook-form field, and it exists because *neither* dialog can wrap
  the picker in `FormControl`: that clones `id`, `aria-describedby` and
  `aria-invalid` onto the child's **root**, which here is the picker's
  container rather than its input. Writing that workaround twice is how the two
  dialogs would drift — one growing a description id or a focus target without
  the other.
- The filter, the ordering and the cancelled flag live in the pure
  `lib/future-journals.ts`, not in the component, so the boundary cases — a
  journal dated *today*, a listing arriving newest-first, an `invited` event
  that is not a cancellation — are asserted without rendering anything.
- **Known duplication, recorded rather than fixed here.** "Is this a cancelled
  event journal?" is now read in three places — `lib/future-journals.ts`,
  `components/journals/JournalListItem.tsx` and `lib/calendarEventHelpers.ts` —
  each over a different input type (`JournalResource`, and `DisplayJournal`
  twice). Unifying them means changing signatures across files this phase has no
  other business in, so it is named here as a follow-up rather than done under
  cover of an unrelated change.

#### The task icon picker

Tasks and lists carry an optional icon from a fixed set (`TASK_ICONS`,
`types/task-icons.ts`, copied from the backend `TaskIcon` enum and add-only).

- **Display.** `TASK_ICON_DISPLAY` (`lib/task-icon-display.ts`) maps each key to
  the `lucide-react` component that draws it and the name people see and search.
  It is a `Record<TaskIcon, …>`, so a key added to the set does not compile until
  it has both. The stored key never follows a lucide rename; only the component
  does. `TaskIconGlyph` draws an icon `aria-hidden`, for rows whose text carries
  the name.
- **`TaskIconPicker`** (`components/tasks/`) is a controlled
  `value: TaskIcon | null` / `onChange` control, following the canvas's *Task
  details* artboard: a search field, one `role="status"` line saying what the
  grid holds ("40 icons", "1 icon", *No icons match "…"*) — capped at half the
  row and wrapping anywhere, because it repeats the query and would otherwise
  squeeze the field off a phone screen — and a scrolling grid
  with **No icon** first. It departs from the artboard in three places: tiles
  are 44px rather than 40px (the phone touch-target rule), a "Chosen: …" caption
  replaces the help line so a sighted user sees the name they would search for,
  and the search field has no magnifier glyph.
- **It is a radio group**, named through `aria-labelledby` on a `<span>` rather
  than a fieldset, for the reason under *Attaching a mention*. Radix supplies
  the roving tab stop: Tab lands on the chosen tile (or the first visible one
  when a search hides it) and the arrows move the choice one tile at a time in
  reading order (ArrowDown is the next tile, not the one below, as in any radio
  group); Home and End move focus without choosing. Each arrow calls
  `onChange`, so a form commits the icon on submit, never on change, and Enter
  in the search field is stopped (`preventDefault`), so a user who searches
  and presses Enter has not submitted the form around the picker. Focus is
  an outline, because the chosen tile already wears a ring: in Tailwind 4 an
  `outline-none` base also needs `focus-visible:outline-solid`. The tiles
  are `RadioGroupPrimitive.Item`s, because `ui/RadioGroupItem` is a fixed 16px
  dot; promote a tile item to `ui/` if a second picker needs one.
- **Search** is a trimmed, case-insensitive substring of the name
  (`filterTaskIcons`), in published order, and never hides **No icon**.
- **Browser coverage** is the list form's E2E (`task-lists.spec.ts`, *List
  form*): search, keyboard, scrolling and the 390px layout, in the dialog the
  picker ships in.
- **Hosts.** The list form puts it in a dialog, the create forms in a popover
  (`TaskFlagIconFields`), and the task details panel inline, as the canvas
  draws it there.

#### Creating a task

`CreateTaskForm` (`components/tasks/CreateTaskForm.tsx`) is the
specification's *Creating a task*, which is four sentences and four rules. It
runs without a dialog, so more than one surface can host it:
`CreateTaskDialog` (`components/journals/CreateTaskDialog.tsx`), triggered from
the `Tasks` card header beside *Attach task*, as the primary action to that
one's outline, and the top bar's New dialog (`NewTaskPanel`). The form's test
ids keep their historical `create-task-dialog-*` names.

- **Where the creating journal comes from is the host's to say**
  (`creatingJournal: CreatingJournalSource`). `POST /api/journals/{id}/tasks`
  takes it from the path either way.
  - `{ kind: 'fixed', id }` — the journal page. The rule "the journal the user
    creates the task from becomes its creating journal; it is never chosen
    separately" holds, so there is no field and it can only be checked on the
    **request**.
  - `{ kind: 'choose', initial? }` — the New dialog, which has no journal
    around it. The navigation specification has it ask, pre-filled with the
    journal being viewed. `CreatingJournalField` wraps the all-journals
    `JournalSearchCombobox` (any of the user's journals can be where a task
    arose) and is a required, schema-validated field with its own
    `FormMessage`. A 404 `TASK_ANCHOR_JOURNAL_NOT_FOUND` lands on the field its
    `meta.anchor` names; a `creating` refusal in fixed mode has no field and is
    left to the toast. The dialog's
  tests assert the URL, and that it holds exactly three inputs, so a fourth
  fails.
- **Offered even when the tasks listing has failed**, unlike the attach
  affordance beside it. Attach is withheld there because it must exclude tasks
  already linked here and reads that set from the listing; creating depends on
  nothing from it. Withholding it would be a restriction with no reason behind
  it, and a journal whose tasks could not be loaded is not a journal a user
  should be unable to write a commitment down in.
- **"No contacts" is the absence of the field, not an empty list.** The create
  attributes forbid extras, so `contact_ids: []` would be a second way of saying
  the same thing. The dialog omits the key and `createTask` drops an empty list
  again on its way to the wire — the rule is guarded twice, which is worth
  knowing before trusting either layer's tests alone.
- **A refusal lands on the field that caused it, and the toast stays.**
  `TASK_DUE_JOURNAL_NOT_FUTURE` has a code of its own and goes to the
  due-journal field with focus; everything else the domain refuses arrives as
  one `TASK_VALIDATION_ERROR` naming its field in `meta.field`, read by
  `taskValidationField` in `lib/api/tasks.ts`. **A refusal naming a field this
  form has no input for is left to the toast** rather than pinned somewhere at
  random, which is the difference between reporting a failure and mislabelling
  one.
- **The text is refused by the schema; the journal gates the button.** Two ways
  of saying "not ready" in one form, deliberately: an empty text has something
  to *say* — a `FormMessage` naming the field — while a missing due journal has
  the picker under it saying so already, and a submit button that stayed enabled
  would offer a request that was never going to be sent.
- **Neither the picker nor the contact combobox is wrapped in `FormControl`.**
  It clones `id`, `aria-describedby` and `aria-invalid` onto the child's *root*,
  which for both is a container rather than an input. Each takes the three as
  explicit props instead — the picker through the shared `DueJournalFormField`,
  and the contacts field assembling description **and** message ids itself,
  because `FormControl` is what would otherwise have paired them.
  `ContactSearchCombobox` grew `describedById`, `invalid` and an `aria-label` on
  its results listbox for this — the last because this dialog is the first place
  it is mounted beside a second listbox.
- **Every field refusal moves focus, and that is accessibility rather than
  polish.** `FormMessage` is a plain paragraph, not a live region, so a message
  nobody is moved to is one a screen-reader user never hears. All three branches
  go through one `reject` helper that sets the error and moves focus together,
  so the next branch cannot be written without it.
- **The field lookup is a `Map`.** `meta.field` is a string the *server* chose,
  and an object literal answers `['constructor']` through its prototype with
  something truthy — which `form.setError` would then take as a field name.
- **Every opening starts empty, and nothing closes over the write.** Both are
  the retarget dialog's rules, adopted deliberately rather than rediscovered.
  - The dialog resets by remounting. Radix unmounts the content on close, and
    the form is keyed per opening too, so a reopen during the exit animation is
    fresh as well.
  - The form tells its host it is busy through `onBusyChange` **before** the
    request leaves. A report from an effect would come a render late, which
    leaves time for an Escape to close over a write already sent. The dialog's
    guard reads a ref for the same reason.
  - A successful create closes without going through that guard, because its
    `onSuccess` arrives before `onSettled` clears busy.
  - Unmounting reports idle, so a host is never left locked by a form it no
    longer shows.
- **Focus on the text field is opt-in** (`autoFocusText`). A host that keeps
  the form mounted while hidden, as the New dialog keeps its panels, must not
  have it take focus. `CreateTaskForm.test.tsx` covers what a host relies on,
  and `CreateTaskDialog.test.tsx` covers the rules through the dialog.

#### Creating a task on a list

`CreateListTaskForm` (`components/tasks/CreateListTaskForm.tsx`) is the New
dialog's *On a list* destination: "an existing list or a new one named inline,
with optional due date or due journal, flag, icon and contacts". It keeps
`CreateTaskForm`'s host contract (`onCreated`, `onCancel`, `onBusyChange`
reported before the request leaves, idle on unmount, opt-in `autoFocusText`,
optional `sharedText`) and is built from one field per part:

- `TaskListChoiceField`: a Select of the active lists ending in *New list…*,
  which then asks for the name below it. The value is a `ListChoice` union
  (`existing` with an id, `new` with a name, or `null`), and the name rule is
  `taskListFormSchema`'s, so a list-name refusal cannot happen. It shows
  *Loading lists…* until the listing arrives, and starts on *New list…* once a
  settled listing is empty.
  Its Select is shared with `TaskPlacementField`, the task details panel's
  List, which ends in *No list (journal task)* instead and takes a
  `TaskPlacement` (`existing` or `none`), so each form holds only the choices
  it can offer.
- `ListTaskDueField`: a `ListTaskDue` union (`none`, `date` with a day, or
  `journal`), so a due date and a due journal together cannot be represented.
  The day is a native date input with `min` set to today in the user's zone;
  the journal is `DueJournalFormField`.
- `TaskContactsField`: the contacts block extracted from `CreateTaskForm`,
  which both forms now render. `ContactSearchCombobox` gives each instance its
  own results listbox id (`useId`), because the dialog mounts two.
- `TaskFlagIconFields`: a Flag `Toggle` and an Icon button opening
  `TaskIconPicker` in a popover. Both travel on the create itself, never a
  follow-up `PATCH`.

**A new list is created first, then the task, in one mutation.**
`useCreateListTaskOnNewList` (`lib/api/list-tasks.ts`) runs both writes in its
`mutationFn`, so closing the dialog between them still creates the task; a
per-call `mutate` callback would be skipped once the form unmounted. When only
the task is refused it throws `ListCreatedTaskRefusedError`, naming the
created list: the choice moves to it, marked touched, and the Select offers
it until the listing's refetch includes it, so a retry makes no second list
and the Select never holds a value it has no option for.

**Refusals land on their fields, with focus:** `TASK_DUE_DATE_IN_PAST`,
`TASK_DUE_JOURNAL_NOT_FUTURE` and a `due` anchor go to the due field;
`CONTACT_NOT_FOUND` to contacts; `TASK_LIST_NOT_FOUND` and
`TASK_LIST_ARCHIVED` to the list; a `TASK_VALIDATION_ERROR` on `text`,
`due_date` or `due_journal_id` to that field. Anything else stays with the
toast. Focus moves once the save has settled (`useFocusWhenIdle`), because a
refusal can arrive while the field is still disabled and `focus()` on a
disabled control does nothing; `CreateTaskForm` moves focus the same way.

**The parts both create forms share are components, not copies:**
`TaskTextField`, `TaskContactsField` (each rendering its own `FormField`),
`TaskFormFooter` and `useReportIdleOnLeave`. An input that reads
`useFormField` sits inside its own `FormItem`, so its `aria-describedby`
names the message that item renders.

#### Attaching a mention

`AttachTaskDialog` (`components/journals/AttachTaskDialog.tsx`) is one of the
two deliberate acts the specification names — "a link is created when the user
deliberately attaches an existing task to the journal they are viewing, or links
a journal to a task from the task itself". Only the first has a surface, because
tasks have no route of their own. It is triggered from the `Tasks` card header,
so it is reachable on a journal holding no tasks at all.

- **The picker names a journal before it names a task, and the scoping is
  structural rather than a policy.** The criterion is that it be "scoped and
  searchable rather than listing every task ... this affordance must not become
  one", and there is no endpoint that lists or searches tasks across journals —
  `GET /api/journals/{id}/tasks` and `GET /api/tasks/upcoming` are the whole
  surface. So the user finds the journal the task is on with the existing
  `JournalSearchCombobox`, and picks out of that journal's own listing. The
  reverse shape — a task search narrowed by journal — would be the global task
  list the specification refuses, wearing a filter, and it would need an
  endpoint built to be one.
- **Two exclusions keep the server's refusals off the screen.** The journal
  being viewed cannot be its own source (`excludeJournalId`), and a task already
  linked here in any role is not offered: one already mentioned here is a no-op,
  and one anchored here is a 409. Nor is a task on the *Lists* card, which the
  section would not show once attached. Both sets come from reads
  `JournalTasksSection` already has, passed down rather than fetched again.
- **Typing over the chosen journal puts it down**, along with the task picked
  out of it. `JournalSearchCombobox` reports `onClear` only when its input goes
  fully *empty*, so editing "Trip planning" into another query would leave the
  field showing one journal while the list underneath still held the other
  one's tasks. `onSearchChange` fires on user input alone and never on a
  selection, which is what makes comparing against the chosen title safe.
- **The search box's contents are the dialog's own state, not derived from the
  chosen journal.** The combobox re-syncs its input whenever its `value` prop
  changes, so a `value` of `source?.title ?? ''` throws away the very keystroke
  that puts the journal down — typing `Beach` over a chosen journal searches for
  `each`, and a whole-value replacement comes back empty. Tracking what was
  actually typed keeps the prop and the input in agreement, so the sync is a
  no-op rather than a rewind. **A caution worth carrying past this component:
  deriving a controlled child's value from state that the child's own callback
  clears makes the callback eat its own input.**
- **The 409 is still rendered against the field**, because that exclusion is
  computed from a cache and a cache can be stale — a task retargeted onto this
  journal from somewhere else is an anchor here by the time the request lands.
  `TASK_JOURNAL_IS_ANCHOR` is mapped through `form.setError` onto the task
  field, and the hook's toast is left in place: the same rule, and the same
  reason, as `TASK_DUE_JOURNAL_NOT_FUTURE` on the retarget dialog.
- **The filter is client-side, over one journal's tasks.** The set is bounded by
  the journal, so narrowing it is not a second request; and narrowing past the
  chosen task *clears the choice*, since leaving it selected would arm the
  submit button over a task no longer on screen.
- **No attach affordance on a failed listing.** The dialog cannot compute its
  exclusions without the set of tasks already linked here, so a failed listing
  would mean offering a picker that could not keep either refusal off the
  screen. The failure line stays exactly as it was.
- **Nothing closes over the write**, as on the retarget dialog and for the same
  reason: Cancel is disabled and Escape refused until the request settles,
  because a `POST` that has reached the server may already have committed and a
  dialog that vanished on Cancel and then toasted "Journal linked" would report
  the opposite of what the user had just asked for. **The parent counts as a way
  of closing it**, which is why `JournalTasksSection` renders its failure line
  only when it has no data: React Query keeps the previous `data` on a refetch
  error and sets the status alone, so a refresh that failed under an open dialog
  would otherwise replace the card and take the dialog with it — a close the
  guard cannot refuse because it never sees it.
- **Escape belongs to whichever thing is open.** `JournalSearchCombobox` closes
  its own dropdown on Escape and lets the key carry on, and Radix's dismissable
  layer listens on `document` in the *capture* phase — so one press would dismiss
  a dropdown and throw the dialog away with it, losing the journal, the filter
  and the chosen task. A React handler cannot get in front of a capture listener
  on `document`, so the interception is Radix's own `onEscapeKeyDown`, gated on
  the `aria-expanded` the combobox already publishes. A second press, with no
  dropdown open, still closes the dialog.
- Accessibility: the options are a real `RadioGroup`, so arrow-key navigation
  and a roving tabindex come from Radix rather than from a hand-rolled listbox —
  which is why this surface needs no `jsx-a11y` suppression. The group is named
  through `aria-labelledby` pointing at a `<span>`, because a `<label>` cannot
  name a `radiogroup` and a `<fieldset>`/`<legend>` would wrap it in a *second*
  group carrying the same name, which a screen reader reads out twice. Focus on
  open is set explicitly with `onOpenAutoFocus` rather than left to Radix's
  first-tabbable default; and one `role="status"` line states what the picker
  currently holds in *every* state — including the ordinary one, so a list that
  changes under a filter does not change silently.
- **The field stays mounted while a journal is named**, not only while there are
  options, because the server's refusal is written onto it: if the list emptied
  between the submit and the 409 arriving, `FormMessage` would not be in the
  document to receive it and only the toast would survive.

#### Removing a mention

`DetachMentionButton` (`components/journals/DetachMentionButton.tsx`) is the
other half: "intermediate links can be removed. The creating and due links
cannot be removed, only replaced in the case of the due journal."

- **The affordance belongs to the row's *group*, not to the task.** A task can
  be due in this journal *and* mentioned in it — a retarget onto a journal it
  already mentioned produces exactly that — and the listing renders it once per
  group. So the section passes each group's role down through `JournalTaskRow`
  to `JournalTaskActions`, and one commitment shows a remove under *Mentioned*
  and none under *Due*. Reading `link_roles` instead could not tell the two rows
  apart, because it says the task is both.
- **The rule is a table, `linkRemovable(role)` in `lib/task-display.ts`**, not
  an inline comparison — the idiom the status offer table and the lapse wording
  already follow, and what lets one test assert it exhaustively over the role
  enum without rendering anything.
- **Mounted inside the actions group**, so it shares the group's `aria-busy` and
  the per-task in-flight lock — a detach is a write against the same task as
  everything else there. It does **not** inherit the group's
  `aria-describedby`: that names the commitment when the group is *entered*, so
  a user tabbing straight to one button hears its name without the task. True of
  every button in that group since Phase 17, and not this phase's to change for
  one control.
- **No confirmation.** Deletion is gated because it is permanent and takes the
  task off every journal it is linked to; a mention is one link, and the way
  back is the attach affordance in the same card. What it borrows from delete is
  the presentation — icon-only, `ghost`, muted, never the destructive variant —
  because it is still not one of the ordinary status moves. It is placed before
  delete, which stays last.
- **It stays locked once the write has *succeeded*, not only while it is in
  flight.** The row leaves the listing when the invalidated refetch returns,
  which is a round trip after the `DELETE` resolves, and the shared in-flight
  guard goes false the moment it does. A second press in that window is refused
  — a journal holding an anchor role keeps its intermediate link removable, and
  the service raises rather than answering idempotently the second time — so the
  user would see "Journal unlinked successfully" followed by an error naming the
  anchor, reading as though the removal had failed. A *failed* detach unlocks:
  the link is still there, so the way to try again must not be locked away with
  it.

#### Journal and contact writes invalidate `taskKeys.all`

A task's read shapes **embed** the entities they reference rather than pointing
at them: `due_journal.title`, `due_journal.date`, `due_journal.cancelled`, the
derived `lapsed` / `lapse_reason`, and each contact's `display_name` and
`photo_url` all arrive inside the task payload. So `useUpdateJournal`,
`useUpdateJournalField`, `useDeleteJournal`, `useMergeJournal`,
`useUpdateContact`, `useUpdateContactField`, `useDeleteContact` and
`useMergeContact` name `taskKeys.all` alongside their own key sets.

The **lifecycle** hooks are in that list for a reason of their own, not merely by
symmetry: a merge re-points the absorbed journal's task links at the survivor
and deletes the source contact outright, and deleting a journal that is only an
*intermediate* link is permitted and removes that link. Each changes the
membership of a task listing rather than just the values inside it. The `create`
hooks are deliberately absent — a new journal or contact cannot be attached to an
existing task yet — as is `useToggleContactFavourite`, since a task's contact ref
carries only id, display name and photo.

- **This is the "names only the namespaces its change can reach" rule pointing
  the other way.** The rule constrains a *task* mutation from over-invalidating;
  it equally obliges a journal or contact mutation to name the task namespace,
  because that is a namespace its change genuinely reaches.
- **`all` rather than `journalLists()`**, because all three sibling namespaces —
  `detail`, `journalList` and `upcoming` — carry the same embedded refs. That is
  the reachable set exactly, not an over-broad sweep.
- **The lapse marker is why this is not cosmetic.** Moving a journal's date into
  the past, or cancelling it, is what *lapses* the tasks due in it — and the
  journal's own detail view is displaying those tasks. Without the refresh the
  user edits the date and the task section below goes on claiming the task is
  fine for the whole five-minute `staleTime`.

#### Task writes invalidate `journalKeys.lists()`

The mirror of the rule above, and it arrived with the journal list's tasks-due
badge: the list row now embeds a fact derived from tasks, so a task write
reaches a journal namespace and has to name it. `useCreateTask`,
`useUpdateTask`, `useRetargetTask` and `useDeleteTask` name
`journalKeys.lists()`; without it a user who ticks a task done on a journal and
returns to the list is told it is still waiting on one, for the whole
five-minute `staleTime`.

- **`lists()` is the reachable set exactly**, not `journalKeys.all`. Only the
  list endpoint computes the count — search and a contact's journals leave it
  null and render no badge — so invalidating those would refetch pages whose
  answer cannot have changed. `lists()` covers the infinite lists too, since
  their key is built from it.
- **Two task mutations are deliberately excluded**, and that is what makes the
  rule a rule rather than a sweep: linking a **contact** and attaching a
  **mention** both leave `journalKeys.lists()` alone, because the count reads
  the *due* anchor only. Each is asserted by name, beside the exhaustive
  key-set match that would already have caught it.
- `useUpdateTask` names it even though a **text-only** edit cannot move a count:
  the same PATCH carries the status, and the hook would have to read its
  variables back to tell the two apart. One redundant refetch is the right side
  to err on against a badge that lies for five minutes.
- **A timezone change invalidates it too.** The count's lapse verdict is
  reached in the user's *configured* zone, so `useUpdateTimezone` names
  `journalKeys.lists()` and `taskKeys.all` alongside its own namespace —
  otherwise correcting your timezone leaves you looking at badges and lapse
  markers decided in the old one for five minutes. The task half of that was a
  pre-existing gap; the journal half arrived with this badge. `journal-keys.ts`
  is what makes it expressible: `journals.ts` imports `settings.ts`, so naming
  the key from there would close the same cycle again.
- **Crossing local midnight is *not* handled, deliberately.** A journals page
  left open and focused across midnight can keep rendering a badge for a task
  that has just lapsed, until the next refetch. Nothing fires at midnight, so
  there is no mutation to hang an invalidation off, and the alternative — a
  `today` term in `journalKeys.list()` — would rewrite the key every journal
  list query is built on to fix a staleness the whole app shares: the lapse
  marker on task rows and the dashboard's upcoming window have the same
  property, for the same reason. The server stays the authority and the view
  self-corrects on the next refetch. **Recorded as a follow-up**, to be solved
  once for every date-derived read rather than piecemeal for this badge.
- **`journalKeys` moved to `lib/api/journal-keys.ts`**, re-exported from
  `journals.ts` so no call site changed. The obvious version of this — having
  `tasks.ts` import `journalKeys` straight from `journals.ts`, which already
  imports `taskKeys` back — closes a **runtime import cycle**, and it does not
  survive contact with the suite: a test that partially mocks the journal client
  through `jest.requireActual` re-enters `journals.ts` while its own top-level
  `const`s are in the temporal dead zone, and the whole file fails to run with
  `Cannot access 'calendarKeys' before initialization`. The reasoning that the
  cycle was safe "because both directions are only used inside functions" was
  wrong: what matters is when the *modules* are evaluated, not when the
  functions are called. Keys have no dependencies of their own, so lifting them
  out removes the cycle instead of arguing about it.

#### The journal list's tasks-due indicator

`JournalListItem` renders a `tasks-due-badge` beside the row's existing
list-level indicators, from the `tasks_due_count` the list endpoint carries. It
is the specification's "lightweight indicator that a journal has tasks due in
it, consistent with the other list-level indicators".

- **Consistent means the same vocabulary, not a new one.** Same `Badge`, same
  `ml-2 px-1 py-0 text-[10px] leading-none font-bold uppercase` as the cancelled
  and needs-review markers beside it, and the same slot in the `CardTitle`.
  `variant='secondary'` rather than `destructive`: a journal with commitments in
  it is information, not a problem — `destructive` is what *needs review* means,
  and a row wearing both should not say the same thing twice.
- **Not computed is not zero, and the schema has to say so.** `tasks_due_count`
  is **nullable** on the wire and the transform passes `null` and `undefined`
  through rather than defaulting them. This is load-bearing rather than
  fastidious: only `list_journals` runs the count, so a non-nullable field
  defaulting to `0` would have the *search* payload state that a journal with
  two tasks genuinely due in it has none — an affirmative false claim, not a
  missing one, on the very surface the `/journals` page switches to when the
  user types. Both `null` and `0` render nothing, so the distinction costs the
  viewer nothing; it exists so the payload never asserts something no query
  checked. An integration test reads a journal with two tasks due back through
  the detail endpoint and requires `null`.
- **The short form is for the eye and the long one for the ear.** The badge
  reads `2 due`, which is unambiguous *because the journal it sits on is visible
  beside it* — exactly what a screen reader meeting the badge on its own does
  not have. So the visible span is `aria-hidden` and an `sr-only` sibling
  carries `tasksDueWording(count)`: `2 tasks due in this journal`. A shadcn
  `Badge` is a plain `div` with no role, so what this changes is its announced
  **text content**, not an accessible *name* — and it is why an `aria-label` on
  the span was rejected rather than used: `aria-label` needs a role to attach
  to. A test asserts the `aria-hidden` itself, because without it the badge
  announces "2 due 2 tasks due in this journal" and every other assertion here
  goes on passing. **Recorded as a follow-up:** this row's hierarchy and sync
  indicators put `aria-label` on the lucide `<svg>` itself and have the same
  weakness.
- **The wording lives in `lib/task-display.ts`**, beside `lapseWording` and
  `statusWording`, so the singular and the plural are asserted without rendering
  a row — and so the one module that decides how a task is worded goes on being
  the only one.
- **Four surfaces show a journal row and only one carries a computed count.**
  Only `list_journals` *passes* the counts, so a row from
  `GET /api/journals/search` (the `/journals` page in search mode) or from a
  contact's journals shows **no** indicator — and neither does a journal nested
  under its parent, which `JournalChildrenList` renders from
  `attributes.children`, a `ChildJournalSummary` that carries no count at all.
  The contact endpoint is worth naming because it is **the same helper**:
  `_build_journal_list_resources` is imported by
  `app/api/contacts/controllers.py` and called without the mapping, so it is a
  live caller relying on the nullable guard to leave its rows uncomputed rather
  than stamp a zero on each. Without that guard the contact view would be a
  second surface making the false claim.
  So one journal can show the badge as a top-level row and not as a child. That
  is not an oversight: *Needs Review* is missing from those same rows for the
  same reason, so the **rows** are consistent with the sibling indicator. The
  **payloads** deliberately are not — `has_pending_reviews` is a non-nullable
  `bool` defaulting to `false`, so it tells those same clients that a journal
  has no pending review when nothing ever checked, which is precisely what the
  nullable rule above stops `tasks_due_count` doing. **Two follow-ups
  recorded:** widening the count to those endpoints needs the same batched read
  there, and `has_pending_reviews` wants the same nullable treatment; neither
  is done here, where it would double the surface under test.
- **Lapsed tasks are excluded server-side, and must be.** The specification is
  explicit that a lapsed task produces "no overdue section, no counter, no badge
  and no notification": the user is meant to meet it on the journal, not be
  chased by the listing. The row therefore renders whatever count it is given
  and makes no lapse judgement of its own — the browser's clock is not the zone
  the verdict was reached in, and a second opinion here could only disagree.

#### The journal delete confirmation and list tasks

Tasks on a list never block a journal's deletion: each loses its link to the
journal instead, and one due in it becomes undated. `DeleteJournalDialog`
states how many, read from `GET /api/journals/{id}/delete-preview` through
`useJournalDeletePreview` (key `journalKeys.deletePreview(id)`).

- **Read on every open, shown only when settled.** The query is enabled only
  while the dialog is open and has `staleTime: 0`. The hook sits in the dialog
  body, which outlives the Radix content, so a reopen holds the previous count
  while it refetches; the dialog shows a count only once the read is settled —
  `fetchStatus === 'idle'` **and** succeeded or failed — never the last visit's
  answer. A read paused offline is not fetching and keeps the last open's cached
  success, so neither `!isFetching` nor `isSuccess` alone would do. Window focus
  does not refetch (`refetchOnWindowFocus: false`): that would blank the count
  mid-decision.
- **The confirm waits for the count.** One `role="status"` live region stays
  mounted while the confirmation is open and holds "Checking linked tasks…",
  then the count, the failure line, or nothing. The count arrives after the
  dialog opens, so it has to land in a region already being watched to be
  announced. The region sits inside the `AlertDialogDescription` (rendered
  `asChild` as a `div`), so the description reads it too.
- **Zero says nothing; a failed read lets the delete go ahead.** The delete is
  safe whatever links exist, so the preview informs rather than gates: a
  failure (`retry: false`) says it could not check and enables the confirm.
- **The refusal repeats it.** A delete refused by journal-only tasks changes
  nothing, so the blockers view adds how many list tasks will still lose their
  link once the blockers are cleared.

### The List Task Row

`TaskRow` (`components/tasks/TaskRow.tsx`) is one task on a list, as the list
page, the `/tasks` previews and the *Completed* group draw it (ITER21-002). It
takes a `ListTaskReadResource` — a read with its list non-null, narrowed with
`isListTask` — so a journal-only task, whose reopen needs an acknowledgement,
cannot be handed to it. Journal tasks keep `JournalTaskRow`.

- **Composition.** Checkbox, icon (`TaskIconMarker`: the `TaskIconGlyph`
  hidden and its name, *“House icon”*, as visually hidden text — shared with
  the journal and dashboard rows), text, then a
  meta line under the text, the flag (`TaskFlagMarker`, an `img` named
  "Flagged" in the warning colour) and the contacts (`ContactAvatarStack`), in
  the canvas's order. The meta
  line sits under the text at every width — the *Mobile: list page* artboard's
  layout rather than the desktop *Task row* artboard's inline chips — so one
  layout serves a 390px phone without scrolling sideways. Its free text — the
  task's own and the due journal's title — is `wrap-anywhere`, and the link
  is `min-w-0 max-w-full`: a flex item will not shrink below its min-content
  width, which `break-words` leaves at the longest unbroken word.
- **Dates.** A due date is an outline chip holding a `<time>`; a due journal
  is a link to the journal with its title and date (or *journal cancelled*,
  when it is, since a cancelled due journal leaves the task undated). An
  overdue task shows `overdueWording`'s marker **instead of** its due-date
  chip; a due-journal link stays beside it, as it is where the task is acted
  on. The marker needs `status === not_done` as well as `overdue`, because an
  optimistic tick shows the row done before the refetch clears `overdue`.
- **Status.** `TaskStatusCheckbox` owns the write: checked means done or
  cancelled, ticking takes `MARK_DONE` and unticking `RETURN_TO_NOT_DONE` from
  the list offer table, so a done or cancelled list task is reopened directly.
  It is held per task (`useTaskWriteInFlight`) with `aria-busy` and
  `aria-disabled` rather than `disabled`, so focus stays on it mid-write. A
  cancelled row's visible *Cancelled* marker is the checkbox's description.
- **Contacts are not links.** The avatars are named images; 24px links would
  fall short of the 44px touch target. The task's contacts are acted on from
  its details panel.
- **Details.** The row ends with the `TaskDetailsSheet` trigger, held while
  the task is being written (`useTaskWriteInFlight`). Being part of the row,
  it shows wherever the row does: the list page, the *Completed* group and
  the `/tasks` card previews.
- **Read-only.** `readOnly`, set on an archived list's rows, keeps the row's
  look but takes its writes away: the checkbox is natively `disabled`
  (`TaskStatusCheckbox disabled`, which sends nothing), the text is the plain
  `TaskRowPlainText` (struck through when closed) instead of the inline-edit
  button, and there is no details trigger. Both focus hand-offs skip a
  disabled checkbox for their fallback.
- **Touch targets.** The checkbox's hit area is its own `after:` inset,
  `-inset-[15px]`: an absolute pseudo-element is placed from the 14px padding
  box inside the 1px border, so 15px each way makes exactly 44px (the earlier
  `-inset-3.5` made 42px). `task-lists.spec.ts` probes it with
  `expectTouchHitArea`, since no bounding box measures a pseudo-element. The
  due-journal link is `max-sm:min-h-11`.

### The Task Details Panel

`TaskDetailsSheet` (`components/tasks/TaskDetailsSheet.tsx`) is the canvas's
*Task details*: a task's list, due, flag, icon and contacts, edited together,
with **one Save** (ITER21-002 Phases 15 to 17). It takes `{ id, attributes: TaskReadAttributes }`, which
a list's and a journal's task reads both satisfy, so the list row and the
journal row's action group mount the same component.

- **The trigger is its own.** An icon-only ghost button named *Task details:
  {text}*, 44px on a phone, disabled by the host while the task is being
  written. The panel is a `Sheet` from the right, the full width of a phone and
  480px from `sm` up, scrolling inside itself, with a 44px Close of its own in
  place of the default 32px one.
- **The List field comes first**, as the canvas draws it: `TaskPlacementField`
  (beside `TaskListChoiceField`, which the create form uses), offering the active lists in the user's order —
  plus the task's own list when the listing lacks it — and *No list (journal
  task)*. No list is the value a journal-only task opens on; choosing a list
  puts it on that list. On a list task it is offered only when the task holds
  both a creating and a due journal (`canLeaveList`); otherwise it is shown
  disabled, and a hint under the Select (its `aria-describedby`) says why. The
  due is hidden while No list is chosen, and is never sent for a task leaving
  its list or joining one: `taskDetailsChanges` names it only while the task
  opened on a list and stays on one.
- **Fields by task kind.** A list task gets the due (`ListTaskDueField`: no
  date, a day, or a future journal). A journal-only task gets none: its due
  journal moves by a retarget, with its reopen rules, which the journal row's
  Reschedule already offers. Every task gets a Flag `Switch` (its `after:`
  hit area is `-inset-x-3 -inset-y-3.5`, inset from inside its 1px border, so
  44px tall) and the icon picker inline.
- **Editing a due journal the picker cannot show.** The picker lists future
  journals in a 90-day window, so an overdue, cancelled or far-off due journal
  is not among its options. `ListTaskDueField` takes the task's
  `currentDueJournal` and names it under the picker — *Currently due in Hut
  trip · Mon 2 Mar* — while it is the value. The picker is not told to refuse
  it, so a user who picked another journal can pick it back; choosing it is
  no change.
  It also takes the due the task `opened` with, restored when the user switches
  kinds and back.
- **One PATCH of what changed since the panel opened.** `taskDetailsChanges`
  (`lib/task-details.ts`) compares the form with the values the panel opened
  on — not the live task, so a refetch landing meanwhile never turns an
  untouched field into a change that reverts someone else's. It returns a
  `TaskChangeSet` (the non-empty change `TaskUpdateInput` takes) or `null`,
  built without a cast. Clearing names the kind it clears (`due_date: null` or
  `due_journal_id: null`); setting a day or a journal names only that, as the
  server replaces the other. A Save with nothing changed just closes.
- **The form lives inside the sheet's content**, which Radix unmounts on
  close, so each opening starts from the task as it reads then.
- **Contacts** come after the icon: `TaskContactsField`, the create forms' name
  badges with a *Remove {name}* button and a contact search, so contacts are
  edited one way everywhere (the row keeps its avatar circles). Like every
  field they are held to Save, and Close discards them. The PATCH never
  carries contacts: `taskContactChanges` diffs the opened set against the
  chosen one, ignoring order, into links and unlinks, each its own request to
  the existing `relationships/contacts` endpoints. Their success toasts carry
  a fixed sonner `id` (`TOAST_IDS`), so three links in one Save show one
  toast, not three stacked. On a phone the remove button answers across 44px
  through an `after:` inset and the chips are spaced to keep those areas
  apart; the search input is 44px tall. Removing a contact hands focus to the
  search, as its chip and button are gone.
- **The writes, in order.** A Save sends the contact unlinks, then the links,
  then the PATCH (if anything changed), then the move or removal
  `taskListRelocation` names: `POST /api/tasks/{id}/move` or
  `/remove-from-list`. Contacts go first because a PATCH can take the row out
  of its group and unmount the panel (Cancel task moves it to Completed), and a
  refused link must still find the panel; a link is allowed in any status.
  Each write is awaited with `mutateAsync`, so a write that unmounts the panel
  does not drop the next one. A refused write sends nothing after it and is
  reported by its hook. Each contact write that lands moves the panel's
  baseline (`detailsAfterContactWrite`), so a retry sends only what is still
  outstanding; `detailsAfterPatch` leaves the contacts alone. When the PATCH landed but the move or removal was
  refused, the panel compares a retry against what that PATCH sent
  (`detailsAfterPatch`): the saved edits, keeping the opened due wherever
  the PATCH could not name one (`taskDetailsChanges` shares that rule). So a
  retry sends an edit the user then reverts, and a due the PATCH skipped.
- **A hidden due is not validated.** The schema asks for a finished due only
  while the List is a list, so a half-given due hidden by *No list* never
  blocks the removal.
- **Removal asks first.** Saving with No list opens `RelocationConfirm` (an
  `AlertDialog`; *Keep on list* / *Remove from list*), which says the task
  becomes a journal task due in its due journal, and — when
  `removalLeavesLapsed` — that it will be lapsed as soon as it leaves. That is
  judged on the read model, not a date of the browser's: a task that can leave
  has a due journal and no due date, so its `overdue` is the lapse rule's own
  "the journal has ended"; a cancelled due journal lapses it too; and a task
  closing in the same Save (Cancel task) never lapses. The removal's toast
  says *It has lapsed* when the answer's `lapsed` does.
- **Save closes once its writes land**, and a refusal keeps the panel open with
  the user's values (`useUpdateTask` reports it). While the writes are out the
  panel ignores Escape, the overlay and its Close, so a refusal always finds
  the edits on screen. A local `sending` state holds the panel from a Save's
  first write to its last: each hook's `isPending` alone drops to false for a
  render between two awaited writes. The due is not patched optimistically; the hook's
  settle refresh redraws the rows.
- **Cancel task** sets a not-done task cancelled, in the same PATCH as any
  edits the panel holds, and closes. A done or cancelled task is reopened from
  its row.
- **History**, a link-styled button at the footer's left (44px on a phone),
  opens the task's history in a dialog over the panel (see *The task's own
  change history*). It is a `DialogTrigger`, so it carries `aria-expanded`,
  and it writes nothing: unsaved edits are still in the panel when it closes.
  Like every other control it is disabled while a Save's writes are out, as
  the panel closes once they land.
- **Focus.** Radix returns focus to the trigger on close. The content carries
  its task's `data-task-id`, as the row does, so a list's
  `useRowFocusHandOff` reads focus in the panel as focus on the row: a row
  that leaves the list with the panel open (Cancel task, a move or removal, or
  a refetch landing during the close) hands focus to the next row. The
  removal's `RelocationConfirm` is portalled outside the sheet, so it carries
  the same `data-task-id`. The journal page has no
  hand-off, so a list task whose new due moves it out of a group loses focus
  there, as Reschedule already does.
- **No past-day rule of its own**, as on the create form: the date input's
  `min` is today in the user's zone and the server refuses an earlier day. An
  overdue task's unchanged day is never sent, so its flag can still be edited.
- **E2E:** `task-lists.spec.ts` › *Task details* (a day, the flag and an icon
  kept after a reload; a journal, then no date; Cancel task; 390px with 44px
  targets; moved to the bottom of another list; taken off its list after the
  lapse warning, then lapsed on its due journal; the confirm at 390px) and
  `journal-tasks.spec.ts` › *task details* (a journal-only task's flag and
  icon, and putting it on a list, from its journal row). `openTaskDetails` waits on the trigger's
  `aria-expanded` and then for the slide-in to finish, so the panel's controls
  are measured where they come to rest.

### The List Page

`/tasks/[id]` is one list: a breadcrumb, a header and its open tasks
(ITER21-002 Phase 4), an inline add row and inline text edit (Phase 5), and
the *Completed* group (Phase 11), and reordering (Phase 10). Later phases add
the rest of the header's actions to it.

- **Server route, client view.** `app/tasks/[id]/page.tsx` is a server
  component holding the `metadata` and the `AuthGuard`. It hands the raw
  route segment to `TaskListPage` (`components/tasks/`), a client component,
  because the list and its tasks come from React Query hooks
  (`useTaskList`, `useTaskListOpenTasks`) like every other detail page.
- **One not-found state.** `parseTaskListId` turns away a segment that cannot
  name a list (not a positive whole number up to 2³¹−1, the backend's
  integer column) without a request. `TASK_LIST_NOT_FOUND` from either read
  comes to the same `TaskListNotFound`, so a missing list, another user's and
  `/tasks/abc` all read *List not found*. A server `notFound()` was not used:
  with no `not-found.tsx` it would show Next's default page for one of the
  three.
- **Refusals are not retried.** Both reads take `retryReadUnlessRefused`
  (`lib/api/tasks.ts`): a server or network failure, a 408 or a 429 keeps the
  application's `DEFAULT_QUERY_RETRIES`, any other 4xx gets none. Under the
  default backoff a missing list sat on its skeleton for seven seconds before
  saying so. Any other failure before the page has loaded shows an alert once
  its retries are spent; a failed refetch keeps the page as last loaded, while
  a refetch answering `TASK_LIST_NOT_FOUND` (the list deleted while open)
  turns it into *List not found*.
- **Its own breadcrumb.** `TaskListBreadcrumb` reads Home › Tasks › the list,
  or, for an archived list (`archived`), Home › Tasks › *Archived lists* › the
  list, with the list as `aria-current="page"`. *Tasks* links to the overview,
  44px each way on phones, like *Home*. The layout's pathname `Breadcrumb` is
  hidden on `/tasks/<digits>` (`ROUTES_WITH_OWN_BREADCRUMB`), since all it can
  say there is "tasks › #12", on `/tasks/archived`, which draws its own, and on
  `/tasks` itself, one step from Home under
  its own `h1`, where its 16px links would miss the phone rule.
  `/journals/[id]` still shows both; other `/tasks` routes keep the layout's
  until their own phases decide.
- **Associated journal.** Under the summary the header links the list's
  `associated_journal` as `JournalRefLink` ("Club meeting · Wed 18 Nov", or
  "· journal cancelled"; 44px tall on phones), the link task rows use for a
  due journal. The server resolves the ref on every list read, so nothing
  re-reads the journal and nothing flips once it loads. An unlinked list says
  "Not linked to a journal" from `sm` up and nothing on phones, as the phone
  artboard draws it; an archived list keeps its link.
- **Header.** The icon in a 44px tile (no tile without one), the name as the
  page's `h1`, and `openTasksSummary`'s "7 open · 1 overdue". The counts are
  taken from rows with `status === not_done` rather than the row count,
  because an optimistic tick leaves the row, marked done, until the refetch.
  `TaskListHeader` stays presentational: its `actions` slot, right of the
  name, holds what `TaskListPage` composes into it.
- **An archived list is read-only.** `readOnly` comes from the list's own
  detail (`archived_at !== null`), not each task's `task_list.archived`, so
  the whole page flips at once when an unarchive's answer is stored:
  - no header actions, no add row and no *Add the first task* invitation;
  - every row, open or in *Completed*, is a read-only `TaskRow`;
  - `TaskListArchivedNotice` sits under the header, before the tasks:
    "Archived 2 Oct 2026. This list is read-only until you unarchive it.",
    dated in the user's timezone, with an outline **Unarchive**
    (`useUnarchiveTaskList`, `aria-busy`/`aria-disabled` while out, 44px on
    phones). Unarchiving takes the notice, and the focus on its button, away:
    `TaskListOpenTasks` then puts the cursor in the add row that has just
    appeared, unless focus has already gone somewhere else.
- **Header actions.** `TaskListActions` is a ghost `…` button named *List
  actions* (44px on phones, as are its items) opening a menu of *Rename*,
  *Change icon*, *Link to a journal…* (*Change journal…* once linked),
  *Archive*, *Delete…* and *History*. Rename and Change icon open the list
  form (below), on the name or on the chosen icon. *Archive* archives at once
  (`useArchiveTaskList`), with no confirmation: it is undone in one press from
  the notice that appears under the header, and focus goes back to the
  trigger, which stays for History. Archiving an archived list answers it
  unchanged, so a second press before the first answer needs no guard.
- **Linking a journal.** From `sm` up an outline *Link to a journal* button
  (*Change journal* once linked) sits left of the `…` menu, as the canvas
  draws it; on a phone the menu item is the only way in. Neither shows on an
  archived list. Both open `TaskListJournalDialog`, a confirmed
  react-hook-form dialog over `useUpdateTaskList`:
  - any of the user's journals can be linked, so the picker is the
    all-journals search (`CreatingJournalField`), dated in the user's zone and
    leaving out the current journal; when linked it shows *Currently linked
    to* with the journal and a *Remove link* that sends
    `associated_journal_id: null`;
  - focus lands on the search on open, and goes back to the header button, or
    to *List actions* when the menu item that opened it has gone;
  - while a write is out the form is locked and the dialog cannot be
    dismissed; a success closes it, and the answer and `refreshList` update
    the header, the cards and the sidebar;
  - `TASK_LIST_JOURNAL_NOT_FOUND` (`meta.field: associated_journal_id`) marks
    the search "That journal no longer exists. Choose another." and focuses
    it, with no toast: the list hooks' reporter skips that code;
  - `TASK_LIST_ARCHIVED` toasts and closes it. Every list write (rename, icon,
    journal, archive, unarchive) re-reads the list and its listings after a
    4xx refusal, as delete does, so the page then shows the archived notice;
  - any other failure toasts and keeps the dialog and the choice.
  The search input and every button are 44px on phones; the dialog drops the
  default 32px close button, leaving Cancel and Escape.
- **Delete confirmation.** *Delete…* opens `DeleteTaskListDialog`, an
  `AlertDialog` titled *Delete “{name}”?*: "This can’t be undone. Its tasks,
  open and completed, are deleted with it — except any task that also has a
  creating and a due journal, which stays on those journals. To put the list
  away instead, archive it." It states the rule, not counts: which tasks
  survive depends on each one's journals, and completed tasks load in pages.
  - The title wraps anywhere (`min-w-0 wrap-anywhere`, as `HistoryDialog`'s
    does): the dialog is fixed, so a long unbroken name would otherwise widen
    its content past the panel with no page scroll to show it.
  - *Cancel* and *Delete list* (destructive) are 44px on phones. The confirm
    is a plain `Button`, not `AlertDialogAction`, which would close the dialog
    as it is pressed. While the delete is out both are disabled and every
    close (Escape included) is refused, as in `DeleteJournalDialog`.
  - A 204 replaces the page with `/tasks` (`router.replace`), so Back does not
    return to a list that no longer exists; the hook has already removed the
    list's queries, so the page never re-reads it or shows *List not found*.
  - A 409 `TASK_LIST_CHANGED` keeps the dialog open with a `role="alert"`
    ("Someone else was changing this list, so nothing was deleted. Try
    again.") and the confirm reads *Try again*. Any other refusal closes it,
    the hook having toasted it; after `TASK_LIST_ARCHIVED` the re-read shows
    the archived notice, whose **Unarchive** is the way on.
  - Like the form and the history, the dialog is a sibling of the menu and
    gives focus back to the trigger. It stays mounted when the list turns
    read-only, so a re-read that archives the list mid-request cannot unmount
    it.
- **The list's history** (ITER21-002 Phase 17). *History* opens
  `TaskListHistoryDialog`: the shared `ActivityFeed` over `useTaskListHistory`
  with `entity='task_list'`, headerless, inside `HistoryDialog`
  (`components/history/`), titled *History: {name}*. The dialog's content
  mounts only while it is open, so nothing is read until it is asked for.
  The form and the dialog are siblings of the menu, and each gives focus back
  to the trigger as it closes (`returnFocusTo`), since the item that opened
  it has gone with the menu.
- **An archived list keeps its menu, with History alone** (`readOnly`): its
  history stays readable while nothing else about it can change. This
  replaces Phase 13's "no *List actions* on an archived list" (user decision in
  Phase 17's plan review). Archive and delete are offered only when the list
  is not read-only.
- **Open tasks.** A section named by a visually hidden `h2`, holding a `<ul>`
  of `TaskRow`s in the list's own order. An empty list reads *No open tasks on
  this list* and offers *Add the first task*, a button that puts the cursor in
  the add row.
- **Add row.** `TaskListAddRow` always ends the section, drawn as the canvas
  draws it: a `+`, *Add a task*, and *Enter to add* from `sm` up (no submit
  button; a phone keyboard's Enter adds too). It is a react-hook-form form
  with no validation messages: blank text sends nothing and says nothing,
  since a stray Enter on an always-present row is not a mistake. Enter sends
  the trimmed text through `useCreateListTask`; there is no optimistic row,
  so the task appears at the bottom when the hook's refresh of
  `taskKeys.onLists()` refetches the list, and the success toast announces it
  meanwhile. Focus stays in the row for the next task. Once the add is
  answered the row clears only if it still holds what was sent, so text typed
  while the add was out, and the text of a failed add, survive. A second
  Enter while an add is out is ignored (the mutation's `isPending`, which
  RHF's `isSubmitting` does not cover), so a double press makes one task.
- **Inline text edit.** `TaskRowText` makes a row's text a button named
  *Edit: {text}* that opens an input with *Save* and *Cancel* (Enter and
  Escape too), on the `useInlineEdit` hook every inline field uses, with its
  own toast off so a failure raises one toast (from `useUpdateTask`) beside
  the inline error. It does not use `InlineEditField`, whose 32px buttons
  miss the phone's 44px rule and which leaves focus on the body. The text
  shown is always the cached task's, which `useUpdateTask` patches
  optimistically and puts back on failure. Text is trimmed, blank text is
  refused (*Say what needs doing.*), and text unchanged once trimmed sends
  nothing. Focus returns to the text after a save or a cancel, and to the
  input when a failed save reopens it. While a write holds the task
  (`useTaskWriteInFlight`) the button is `aria-disabled` and will not open,
  but stays focusable, since the hook closes the editor before its own save
  is answered and focus has to land on it. An editor already open will not
  save meanwhile (*Save* is `aria-disabled`, Enter does nothing): the other
  write's rollback restores the whole cached task and would put the old text
  back over the edit. Enter and Escape while an input method is composing
  belong to it (`useInlineEdit` ignores them, for every inline field). Tab order through a row is
  checkbox, text, then any due-journal link.
- **Complete in place.** Nothing new writes: `TaskStatusCheckbox` ticks
  optimistically, and its refresh of `taskKeys.onLists()` refetches the list,
  which no longer holds the task.
- **Focus hand-off.** That refetch unmounts the focused row, dropping focus to
  the body. `TaskListOpenTasks` remembers which row held focus and, when that
  row leaves while focus is lost, moves it to the first row after it that is
  still there (so two quick ticks do not skip a row), else the new last row,
  else the section heading, which is visually hidden except while it holds
  focus. Focus the user has moved elsewhere is left alone, including a click
  on blank space: a blur from a row still on the page forgets the row, while
  the blur of a row being removed (already detached) does not.
  The hand-off is `useRowFocusHandOff` (`hooks/`), shared with the
  *Completed* group. It follows the rows in the order shown, so after a drop
  "the row after" is the one on screen. See
  [Focus rules](#accessibility-guidelines).
- **Reordering** (ITER21-002 Phase 10). The open tasks use the same sortable
  as the overview (see *The Tasks Overview* → *Reordering*), with
  `orientation="vertical"` and the task's text as each item's label:
  - **Every row is registered, not every row has a handle.** `TaskRow`'s
    `sortable` prop makes its `<li>` a `SortableItem` (`SortableTaskRowItem`);
    its `handle` flag shows the `DragHandle` ("Reorder {text}") at the row's
    leading edge, before the checkbox. The page passes `handle` only to a
    `not_done` row while the list has two or more of them, and `TaskRow` hides
    it while the task has a write in flight. A row without its handle keeps an
    empty, `aria-hidden` space of the handle's size, so ticking a row does not
    slide its checkbox from under the pointer. Keeping every shown row
    registered keeps dnd-kit's layout and the drop index in step with the
    page. The dragged row is opaque (`data-dragging:opacity-100` over the
    sortable's own `opacity-50`) with a shadow. An archived list renders plain
    rows with no sortable.
  - **A drop names the open task it now follows.** `planTaskDrop`
    (`lib/list-task-order.ts`) turns the drop index into `after_task_id` for
    `useReorderListTask`: the nearest `not_done` row above, or `null` for the
    top. A ticked row waits on the page until the refetch, and the server
    places a task only after an open one, so such rows are passed over. A drop
    whose anchor is the task's current one (it passed only ticked rows) does
    not move it and sends nothing.
  - **What a screen reader hears matches what happens.**
    `taskReorderAnnouncements` replaces the sortable's announcements on this
    page: the drop message comes from the same `planTaskDrop`, so a drop that
    passes only ticked rows says "Dropped {text}. It stays at position N",
    and one under a ticked row names the place the task is shown in, above
    that row.
  - **No spring-back.** `useDroppedOrder` holds the order the drop shows,
    built with `moveAfter(anchor)` exactly as the hook's optimistic patch is,
    until the cache shows it or the reorder settles. The reorder is settled
    through `mutateAsync`'s promise, since `mutate`'s callbacks are dropped
    for all but the newest call and after an unmount, and its release names
    its own order, so an older drop's release leaves a newer drop's hold.
  - **A changed list.** A 409 `TASK_LIST_CHANGED` shows
    `INFO_MESSAGES.TASK_LIST_CHANGED_WHILE_MOVING` ("This list changed while
    you were moving a task. Try again.") as an info toast; the hook re-reads
    the list. Other failures are the hook's: reported, with the order put
    back.
  - **Phones.** The handle is 44px with `touch-manipulation`, beside the 44px
    checkbox; the row fits a 390px screen with long unbroken text.
- **Completed group.** `TaskListCompletedTasks` sits under the open tasks: a
  Radix `Collapsible`, after `TomorrowDisclosure`. Its trigger is a button in
  an `h2` reading *Completed · 12*, with one accessible name built in code
  (*Completed tasks, 12*) that also names the panel (`role="region"`,
  `aria-labelledby` at the trigger); Radix owns `aria-expanded` and
  `aria-controls`. It starts collapsed on every visit, and is drawn even with
  nothing closed (*Completed · 0*, opening onto *No completed tasks yet.*).
  - **Read on load, not on opening,** so the collapsed toggle can count
    (`useTaskListCompletedTasks`, page 1 of 20). A status write's refresh of
    `taskKeys.onLists()` refetches every loaded page, so the count and the
    rows follow ticks on either side. `TaskListPage` starts the read beside
    its own two, so the count does not wait for them. Until the first page answers, or if it
    fails, the toggle reads just *Completed*; opened, it shows a
    `role="status"` skeleton or an alert with *Try again*. A refusal is not
    retried (`retryReadUnlessRefused`).
  - **Paged by page number** from `meta`, counted from the latest page read,
    so a total that grows between pages is the one shown. *Show N more*
    counts what one click loads (`min(page size, remaining)`), and reads
    just *Show more* if the total no longer adds up. While any read of the group is out
    it is `aria-disabled` and `aria-busy` rather than `disabled`, so it keeps
    focus — a page fetched during a refetch would cancel the refetch and land
    on stale pages (*Try again* waits the same way). Rows are de-duplicated
    by id should two pages overlap;
    a failed page keeps the rows, says *Couldn't load more completed tasks.*
    and offers the button again, as does a page read cancelled by a status
    write's `cancelQueries`. When *Show more* or *Try again* goes with the
    read it started, focus moves to the first task that read brought, else
    the last task before it, else the toggle — unless focus or a pointer went
    elsewhere meanwhile.
  - **Rows are `TaskRow`s,** most recently closed first in the server's order,
    struck through, cancelled ones marked *Cancelled*. Unticking reopens the
    task directly (the list status table); the row stays, unticked, until the
    refetch puts the task back at its old position among the open tasks. The
    shared hand-off then moves focus to the next closed row, the last, or the
    toggle. Text stays editable here, unless the list is archived (above).
  - The canvas's closed date on rows ("Done 12 Nov") is not shown: no task
    read carries `closed_at` (user decision in Phase 11 planning).

### The List Form

`TaskListFormDialog` (`components/tasks/`) is one dialog for a list's name and
icon (ITER21-002 Phase 6). Its `subject` is `{ kind: 'create', onCreated }` —
for the `/tasks` overview's and the sidebar's *New list* — `{ kind: 'create',
journalId }` for a journal page's, or `{ kind: 'edit', list }`, which the
header's actions open. The dialog runs its own mutation (`useCreateTaskList`,
`useCreateJournalTaskList`, `useUpdateTaskList`); lists have one domain, so there is
no adapter as there is for the two tag domains' `TagFormDialog`.

- **The name rule lives in `lib/task-list-form.ts`.** The name is trimmed,
  required, and at most `MAX_TASK_LIST_NAME_LENGTH` (200) **code points**,
  counted with `[...name].length`. The backend's `len()` counts code points, so
  UTF-16 length would refuse an emoji-heavy name the API accepts and leave a
  list named over MCP uneditable here. The client's rule matches the
  backend's (bar a few exotic characters JavaScript's `trim()` strips and
  Python's `strip()` keeps, such as `\uFEFF`), so the backend's name refusals
  cannot be reached from the form, and nothing maps them onto the field; any refusal that does arrive (an archived
  list's 409, a 404, a 5xx) is the hook's toast, and the dialog stays open with
  what was typed.
- **An edit sends only what moved since the form opened.** The form keeps the
  name and icon it opened on, so a refetch of the list while it is open does
  not turn an untouched field into a change that undoes an edit made
  elsewhere. `listChanges` returns the
  `TaskListUpdateInput` naming the name, the icon (`null` to clear) or both,
  or `null` when nothing moved, and then the dialog closes without a request.
  The stored name is compared trimmed, so a name created with spaces over the
  API is not rewritten by an unchanged save.
- **The task dialogs' rules.** Each opening starts fresh: the dialog's
  content is keyed per opening, so a reopen during the exit animation mounts
  a new form and a new focus scope, which takes focus again. Keying only the
  form would keep the old scope, whose open focus has already run, and leave
  focus on the body. jsdom has no CSS animations, so the test gives the
  content an exit animation through `getComputedStyle` to keep Radix's
  Presence mounted. While a save is in flight Cancel and Close are disabled and Escape
  is refused: the form reports saving through `onSavingChange` before the
  request leaves, and the dialog's guard reads a ref. Each opening clears that
  ref, because a host that closes the form mid-save never hears its callbacks. `onCreated` is a per-call mutation callback, so
  it does not fire once the form has unmounted, and a host that navigates from
  it never does so after the user left.
- **The icon field** passes `value` and `onChange` only: no `FormControl`,
  which would clone `id` and `aria-*` onto the picker's root `<div>`, and no
  `FormLabel`, since the picker labels its own group *Icon*.
- **Focus.** `initialFocus` is `'name'` (focused and selected) or `'icon'` (the
  checked radio, *No icon* included). `onOpenAutoFocus` is prevented and the
  target focused directly. The dialog has no `DialogTrigger`, so Radix has
  nothing to return focus to on close and would leave it on the body:
  `useReturnFocus` returns focus to the element that was focused as it opened
  (a `/tasks` or sidebar *New list* button). A host passes `returnFocusTo` for
  when that opener has gone. `TaskListActions` renders the form as the menu's
  sibling and passes it a `returnFocusTo` naming *List actions*: the item that
  opened it is gone by then. The closing menu does not
  take focus back from the form — the modal dialog's focus scope sits above
  the menu's, so its hand-back never fires (measured in Firefox and Chrome
  with a focus listener on the trigger) — so the menu needs no guard. The E2E
  waits for the menu to leave the DOM, not for `getByRole('menu')` to be
  hidden: the open dialog hides the menu from the accessibility tree at once,
  before its exit animation ends.
- **Phones.** The Name field, Save, Cancel and the dialog's own close button
  (`showCloseButton={false}` and a `size-11 md:size-8` close, as in the New
  dialog) are 44px below `sm`; the content scrolls within `max-h-[90dvh]`.

### The Tasks Overview

`TasksOverview` (`components/tasks/`) lists every **active** list in the
user's order (`useTaskLists()`, which reads `archived=active`; template lists
never come back from it). It has an `h1` *Tasks*, a summary line,
`tasksOverviewSummary` ("4 lists · 26 open tasks", summed from the listing's
`open_task_count`), and a `<ul aria-label="Lists">` with one keyed `<li>` per
list, each a `SortableTaskListItem` (see *Reordering* below).

- **Two layouts, switched by CSS.** Each `<li>` holds both a `TaskListCard`
  (wrapped `max-sm:hidden`) and a `TaskListLinkCard` (wrapped `sm:hidden`).
  `display:none` takes the hidden one out of the accessibility tree and the tab
  order, so each width exposes one, and there is no first-paint flash, which a
  JS media query would cause. Jest applies no CSS, so suites find each card by
  its test id (`task-list-card-{id}`, `task-list-link-card-{id}`). The `<ul>`
  is a `minmax(min(100%,20rem),1fr)` grid from `sm` up and a stack below it.
- **The desktop card** (`TaskListCard`, the *Tasks overview* artboard) is an
  `<article>` named by its `h2`, whose link is the list's name. An "N open"
  badge sits beside it, then the first `TASK_LIST_PREVIEW_SIZE` (3) open tasks
  as the shared `TaskRow`, tickable in place, then an "N more" link whose
  visually hidden text names it in full ("4 more tasks on House").
  `useRowFocusHandOff` sits on the preview `<ul>`, with the name link as its
  fallback, so a keyboard tick hands focus to the next preview row.
  A list linked to a journal shows a `JournalRefLink` (`task-list-card-journal`)
  under the header, which goes to the journal.
- **The phone row** (`TaskListLinkCard`, the *Mobile: Tasks tab* artboard) is
  one 72px link, with no checkboxes: on a phone this screen is for preview and
  navigation. It is named by the list's name and described by "N open", an
  "N overdue" line and a one-line note.
  - A list linked to a journal names the journal, "Feathertop hut trip · Sat 21
    Nov" (`journalRefWording`), as the artboard's third row does. The ref comes
    with the listing, so the note shows at once, while the tasks load and after
    a failed read too. The row is one link, so the journal is text here, not a
    second link.
  - Otherwise the note comes from `listCardPreviewNote`: the first open task,
    in list order, that is dated and **not overdue**, reads "Next: {text} ·
    {when}" (the overdue line already counts overdue tasks); failing that, the
    first three texts, with "…" when more are open.
- **One read per list.** Both cards call `useTaskListCardRows`, which wraps
  `useTaskListOpenTasks(id)`. The two share one query key, so a list costs one
  `GET /api/task-lists/{id}/tasks`. The hook counts open and overdue rows by
  `status`, so an optimistic tick drops the count at once. It falls back to
  `open_task_count` while loading or after a failed read, and reports `gone`
  for a list deleted since the listing (`TASK_LIST_NOT_FOUND`). A gone card
  says so and stops linking. A task write invalidates every list's open tasks
  and the listings, so one tick re-reads each card and the summary.
- **Creating.** One `TaskListFormDialog` in create mode is opened by:
  - the header's *New list* (from `sm` up);
  - a dashed full-width *New list* under the rows (below `sm`);
  - the empty state's *Create your first list*.

  The empty state is the only one of the three that shows while there are no
  lists. `onCreated` goes to `/tasks/{id}`, and Cancel gives focus back to
  whichever button opened the form.
- **The way to the archived lists.** `ArchivedTaskListsLink` is a 52px
  bordered row linking `/tasks/archived`: an archive icon, *Archived lists*,
  "· N" and a chevron, named "Archived lists, N". It sits under the lists (on
  a phone, after the dashed *New list*) and shows in the empty state too. N is
  page 1's `total_count` from `useArchivedTaskLists()`, the archived page's own
  unfiltered read, so one cache entry serves both; it is left out until that
  read answers, and after a failure.
- **Reordering** (ITER21-002 Phase 9). `TaskListGrid` uses the shadcn-registry
  sortable, `components/ui/sortable.tsx` (`@diceui/sortable`, Radix variant,
  built on dnd-kit), rather than wiring dnd-kit by hand: `Sortable`
  (`orientation="mixed"`, since from `sm` up the lists are a grid: corner
  collision, rect sorting, the drag kept inside the `<ul>`) with
  `getItemValue` and `getItemLabel`, and `SortableContent asChild` on the
  `<ul>`. Its `DndContext` takes a `useId()` id, so the live region and
  instructions hydrate with stable ids.
  - **One handle per list.** `SortableTaskListItem` is a `SortableItem asChild`
    on the `<li>`, which stays a plain list item with no tab stop. A
    `DragHandle` (`SortableItemHandle asChild` on a ghost `Button`) is a grip
    named "Reorder {name}", beside both cards, 44px square on phones. Only the
    handle starts a drag: the cards are full of links and checkboxes. With
    fewer than two lists no handle is shown; the item is not `disabled`, which
    would dim it and make it unclickable.
  - **Mouse, touch and keyboard** are the component's sensors: a mouse drag
    after 4px; on touch a press-and-hold of 250ms, and the handle is
    `touch-manipulation` so a swipe across it still scrolls the page; and
    dnd-kit's standard keyboard: Space or Enter picks up, the arrow keys move
    to the nearest list in that direction (in the grid, Up and Down change
    row and Left and Right move along it; on a phone's one column they step a
    list), Space, Enter or Tab drops, Escape cancels. dnd-kit scrolls the
    destination into view as it moves.
  - **Announcements** are the component's: the list's name and its 1-based
    place ("Grabbed House, position 2 of 4. …", "House, position 1 of 4.",
    "Dropped House at position 1 of 4.", "Cancelled. House is back at
    position 2 of 4."), never its id.
  - **Drop.** `onMove` gives the `overIndex`, the index of the list dropped
    over, which is both `moveToIndex`'s remove-then-insert index and the
    backend's index among active lists. `useMoveTaskList` sends it and
    patches the shared `archived=active` listing optimistically, so the
    sidebar's entries follow with no change of their own. That patch lands
    only after the hook has cancelled in-flight reads, so `useDroppedOrder`
    (`components/tasks/`) holds the dropped order until the listing shows it
    or the move settles, and shows the listing as it is if a list has come or
    gone since the drop; without it the card springs back for a frame.
    dnd-kit puts focus back on the moved list's handle after a keyboard drop
    (asserted in RTL and E2E).
  - **Failure** is the hook's: the order is put back, a toast says why, and
    the listing is re-read.

### The Journal's Lists

`JournalListsSection` (`components/journals/JournalListsSection.tsx`) is the
journal page's *Lists* card, above *Tasks* (the *Journal page: associated
lists* artboard), over `useJournalTaskLists`.

- **An active list** (`JournalTaskListCard`) is an `<article>` named by its
  `h4`: "12 open · 1 overdue · 6 done", its first five open tasks as the shared
  `TaskListPreviewRows`, the list page's `TaskListAddRow`, and a link to the
  rest. A ticked task moves from open to done at once, before the refetch.
- **An archived list** is the shared `ArchivedTaskListRow`, with an *Archived*
  badge and a note such as "Read-only · all 5 tasks closed". It shows no tasks.
- **Link a list** (`LinkTaskListDialog`) offers the active lists not already
  linked here. A list has one journal, so for one linked elsewhere the dialog
  names the journal it would leave.
- **New list** is the list form with a `journalId`. `POST /api/task-lists`
  takes no journal, so `useCreateJournalTaskList` creates and then links in one
  mutation with one toast. If the link fails the list is kept, and the toast
  points to *Link a list*.
- **The menu** (`JournalTaskListMenu`) unlinks or archives at once, with no
  confirmation, as the list page does.
- **Focus.** Both dialogs give it back to their button. When an
  active list leaves with focus in it or its menu, the *Lists* heading takes it; an unarchived row hands it to the
  next archived row, else to the heading.
- **States.** Nothing while loading; one line with both buttons when there are
  no lists or the read failed, since neither button needs it.
- **E2E:** `task-lists.spec.ts` › *Journal page lists*.

### The Archived Lists Page

`/tasks/archived` (`app/tasks/archived/page.tsx`, a static segment resolved
before `[id]`, under `AuthGuard`) renders `ArchivedTaskLists`
(`components/tasks/`), the *Tasks — archived* artboard. It draws its own
breadcrumb, `TaskListBreadcrumb name="Archived lists"`: Home › Tasks ›
*Archived lists*. The layout `Breadcrumb` is hidden there, as on `/tasks` and
`/tasks/{id}`.

- **One paged read.** `useArchivedTaskLists({ name })` reads
  `archived=archived` a page of `ARCHIVED_LISTS_PAGE_SIZE` (20) at a time,
  newest archived first (`archived_at DESC, id DESC`, server-side). Its answer
  is typed `ArchivedTaskListSummaryResource`, whose `archived_at` is a string:
  the filter guarantees it. The key sits under `taskListKeys.listings()`, so
  every list write's refresh reaches it. Rows are de-duplicated by id should
  two pages overlap.
- **Header.** An `h1` *Archived lists* (`tabIndex=-1`, the focus fallback), and
  a summary from `archivedListsSummary`: "N lists, newest first." or, filtered,
  "N lists match." / "1 list matches.", the latest page's `total_count`,
  followed by "Archived lists are read-only until unarchived." The summary is
  an `aria-live="polite"` region, so the count a filter leaves is announced.
- **Filter.** A `role="search"` region holding a search input named *Filter
  archived lists by name*, debounced 300ms (`useDebounce`) and trimmed; a blank
  filter is left out of the query rather than refused. It is a plain controlled
  input, not a react-hook-form `Form`: there is nothing to submit or validate.
- **Month groups.** `groupByArchivedMonth` (`lib/archived-task-lists.ts`)
  splits the server's order into runs by the month each list was archived in
  the **user's timezone** (`useUserTimezone`, derived on every render, never
  seeded), keyed `YYYY-MM` and titled "November 2026" (`enAU`). Each group is a
  `<section>` named by its `h2`, holding a `<ul>`.
- **A row** (`ArchivedTaskListRow`, an `<li data-list-id>`) holds the icon tile
  if the list has one, the name as a link to its read-only page, the note from
  `archivedListNote` ("Archived 2 Oct · 2 tasks still open", "1 task still
  open", "no open tasks"), and an outline **Unarchive** named *Unarchive
  {name}*. Unarchive is `aria-busy`/`aria-disabled` (never `disabled`, which
  would drop focus) from the press until the refetch takes the row away, or
  until a read of the archived lists fails after the press (the page's
  `errorUpdatedAt` against the write's `submittedAt`), which leaves the row
  standing and the button ready. A 404 shows its toast and leaves the button
  ready.
- **Paging.** *Show N more* (N is the smaller of a page and what is left) is
  busy while any read is out. A failed next page keeps the rows and shows an
  alert with *Try again*.
- **States.** A `role="status"` skeleton while the first page is out; a
  first-load failure alert with *Try again*; "No archived lists" (with "Lists
  you archive appear here."); and, filtered, "No archived lists match
  “{name}”". A failed refetch keeps the rows.
- **Focus.** Both hand-offs take `RowFocus { idAttribute: 'data-list-id',
  target: 'button' }`, so focus moves to a row's Unarchive (see
  [Focus rules](#accessibility-guidelines)):
  - `useRowFocusHandOff`: an unarchived row leaving gives focus to the next
    row, else the new last row, else the `h1`. The window losing focus while
    the row is leaving does not count as the user moving away;
  - `useFocusAfterRead`: *Show more* or *Try again* leaving gives focus to the
    first row the read brought, else the last row before it, else the `h1`.
- **Phones.** Rows wrap; the name link, Unarchive, *Show more* and the filter
  are 44px targets below `sm`, and names break with `wrap-anywhere`.

### The Sidebar Tasks Section

The sidebar's **Tasks** section (ITER21-002 Phase 8) sits between Journals and
Integrations in the desktop rail. A phone reaches its lists through the Tasks
tab and the `/tasks` overview instead.

- **What it holds.** *All lists* (`/tasks`), then `SidebarTaskLists`
  (`components/layout/`): one entry per active list in the user's order,
  linking `/tasks/{id}`; then `SidebarNewList`, *New list*. *Templates* and timely instance lists join it in
  ITER21-007, once their pages exist; the section links only to pages that
  exist.
- **One read.** The entries read `useTaskLists()`, the `archived=active`
  listing the Tasks overview reads, so the two share a cache entry. A task
  write's `REFRESH_LIST_COUNTS` refreshes the counts, and a list write's
  refresh adds, renames and removes entries. The entries mount only while the
  section is expanded.
- **Signed in only.** The sidebar sits outside `AuthGuard` and stays mounted
  through a session expiry, which leaves the query cache in place. So the
  shell renders every section's content slot (the contact and journal tag
  trees, the task lists) only while `useAuth()` reports someone signed in: a
  signed-out visitor sees the section links alone, and no listing is read.
- **Open by default.** The section sets `defaultExpanded`, and
  `SidebarContext`'s defaults hold `Tasks: true`. A stored state from before
  the section existed is merged over the defaults, so it opens too.
- **An entry** is named by the list alone (`aria-labelledby`) and described
  by its count, "N open" (`aria-describedby`), as `TaskListLinkCard` is. The
  visible count is `aria-hidden`, the icon is decoration with a blank slot
  when the list has none, and a long name truncates. The current list carries
  `aria-current="page"`. *All lists* matches `/tasks` exactly, so on a list's
  page only its own entry is current. The archived lists page
  (`/tasks/archived`), reached from the overview, marks *All lists* too, as the
  canvas *Archived lists* artboard draws it; an archived list's own page marks
  nothing, since archived lists have no entry.
- **A linked journal** is a second, muted line under the name ("Club meeting ·
  Wed 18 Nov", `journalRefWording`), as the Phase 8 artboard draws it, and the
  entry's description becomes "Club meeting · Wed 18 Nov, 3 open". It is text,
  since the entry is one link. The sidebar is desktop-only, so phones see the
  journal on the overview row instead.
- **Loading and failure** follow the tag trees: a disabled "Loading lists..."
  row, and nothing at all when the listing fails. *All lists* still reaches
  the overview, which says why.
- **New list** opens `TaskListFormDialog` in create mode, as the overview's
  does. It is described by the section header (`aria-describedby`), as each
  section's Create Tag is, which tells it apart from the overview's *New list*
  without changing its name. `onCreated` closes the form, then goes to the new
  list.
- **Section content** is a slot: a section's `renderContent` renders after its
  items. It holds the contact and journal tag trees and the task lists.
- **The tag tree is shared.** `TagTree` (`components/layout/tag-tree/`) renders
  a namespace's tree from a `TagTreeOptions` (tag adapter, list path, test-id
  prefix, label, per-row wrapper), and `useActiveLinkCheck`
  (`components/layout/useActiveLinkCheck.ts`) marks the current link. The
  sidebar and the phone Tags sheets both use them.

### TypeScript Integration

- Define interfaces for all component props
- Use generic types for reusable components
- Implement proper type guards for data validation
- Use discriminated unions for variant props
- Ensure type safety across component boundaries

## Design System

### Color Palette

- Use semantic color tokens from shadcn/ui
- Implement proper dark mode support
- Use CSS custom properties for theming
- Maintain consistent color usage across components
- Test color contrast for accessibility compliance

### Typography

- Use consistent font scales and weights
- Implement proper heading hierarchy
- Use semantic text classes for different contexts
- Ensure readable line heights and spacing
- Support responsive typography scaling

### Spacing and Layout

- Use consistent spacing scale (4px, 8px, 16px, etc.)
- Implement proper component spacing
- Use flexbox and grid for layout patterns
- Maintain consistent component proportions
- Support responsive layout adjustments

## Performance Optimization

### Code Splitting

- Implement route-based code splitting
- Use dynamic imports for heavy components
- Lazy load non-critical components
- Optimize bundle sizes with tree shaking
- Monitor bundle analysis regularly

### Image Optimization

- Use Next.js Image component for optimization
- Implement proper image lazy loading
- Use appropriate image formats (WebP, AVIF)
- Provide responsive image sizes
- Optimize images for different screen densities

### Rendering Optimization

- Use React.memo for expensive components
- Implement proper key props for lists
- Avoid unnecessary re-renders
- Use useMemo and useCallback appropriately
- Profile component performance regularly

## Testing Patterns

### Component Testing

- Test component rendering with various props
- Verify user interactions and event handling
- Test accessibility features and keyboard navigation
- Mock external dependencies and API calls
- Use realistic test data and scenarios

### Integration Testing

- Test component integration with forms
- Verify data flow between components
- Test error handling and edge cases
- Ensure proper loading and error states
- Test responsive behavior across breakpoints

## Australian Localization

### Date and Time Formatting

- Use DD/MM/YYYY date format
- Implement proper timezone handling (AEST/AEDT)
- Use Australian English date terminology

### Language and Terminology

- Use Australian English spelling and terminology
- Implement proper currency formatting (AUD)
- Use Australian business terminology
- Support metric units and measurements
- Provide Australian-specific help text and examples

## Home Dashboard Page

The home page (`src/app/page.tsx`) is the user's daily briefing, replacing the
placeholder card grid it used to render. Its layout contract is the
[Home Dashboard Wireframe](../design/home-dashboard-wireframe.md), whose
elements are numbered **W1**–**W33**.

- **API adapter**: `src/lib/api/home-dashboard.ts` — a single TanStack Query
  hook (`useHomeDashboard`) over the singleton `GET /api/home-dashboard`
  resource, typing the whole payload: the four sections in their
  `{status, data}` envelopes, and `meta.anchor`. The specification requires the
  four sections to be retrievable together, one round trip rather than four.
  Everything the hook returns comes from **one** query key, so any number of
  concurrent callers dedupe into a single fetch — asserted directly, with four
  simultaneous mounts issuing one request.

  `page.tsx` calls it for the header's day — the header takes that day as a
  prop, which keeps it a pure function of the anchor and testable without a
  query — and **the summary card calls it itself**. The three section cards
  will as their phases land, rather than being handed props from the page,
  because a card that owns its own read owns its own loading and unavailable
  states: the per-section resilience the specification asks for. The dedupe
  guarantee is what makes that free, and it is asserted with the card mounted.
- **Section availability**: a section reports `ready` (an empty payload is a
  real answer — nothing scheduled, nothing due) or `unavailable`, where `data`
  is `null`. *Unavailable* covers both "could not be read" and "there is none",
  a distinction deliberately absent from the wire, so surfaces render it as
  "nothing to show here" rather than as an error. One section failing never
  fails the request or the others.
- **The date comes from the server, never the browser.** Every window is
  anchored on today in the user's *configured* timezone, server-side, and
  `meta.anchor.date` is what the header labels the page with
  (`DashboardPageHeader`, **W2**). The browser's today can differ from it, and
  labelling server-gathered evidence with a client-derived day would put the
  wrong date on the whole page. Until the anchor arrives the header shows no
  date at all — a wrong date is worse than none. `formatIsoDateLong` in
  `src/lib/date-utils.ts` writes it (`EEEE, d MMMM yyyy`, en-AU), parsing the
  anchor as a *local calendar date* so an already-resolved day is never shifted
  again.
- **Page frame**: the page adds no chrome and no container of its own (**W1**).
  The root layout already supplies `main.md:pl-64 > .container.mx-auto.px-4.py-6`,
  and a container nested inside that one is the likeliest source of horizontal
  overflow at mobile widths.
- **Section grid**: `grid-cols-1 lg:grid-cols-3 items-start gap-4` beneath the
  summary (**W3**). `items-start` lets the columns size independently, so a
  short Upcoming-dates card does not stretch to match a tall Agenda; below `lg`
  the three stack in DOM order — Agenda → Tasks → Upcoming dates.
- **Summary card**: `DashboardSummaryCard` is the page's headline (**W5**–**W10**),
  full width between the header and the grid, drawn apart from the evidence
  cards with `bg-primary/5 border-primary/20` and a primary accent bar down its
  left edge. It is a `<section aria-labelledby>` named by a **visible** `h2`
  ("AI Daily Summary"), so the outline runs `h1` → the card's `h2` → the
  sections' `sr-only` `h2`s → the card headings.
  - It reads the summary from the **dashboard payload**, which is a plain read
    of the same row the journals view shows. **It obtains one the payload does
    not have** (ITER18-005 Phase 8, `useObtainTodaySummaryOnLoad`): once per
    mount and anchor day, when the first settled read of today has no prose, it
    reads `GET /api/journals/daily-summary/{date}` — the read that regenerates a
    missing, invalidated or stale summary — and reads the dashboard back when
    that answer carries a row. It reads and never forces; its read-back waits
    for any *task* write in flight, and settles however the read-back ends.
    A read counts as settled only once this mount has made it, succeeded and
    finished (`isSettledDashboardRead`); the page refetches on mount so every
    visit makes one.
    While it obtains, the card shows **W8** and Regenerate is busy.
  - **A generated summary the card has drawn is held for the visit**: prose,
    key stats and no badge stay when a later read of the same anchor day
    withholds them — a task tick invalidates today, so the tick's own refetch
    reports it generating — until a newer generated read arrives or the anchor
    day moves on. The next load brings the refreshed one.
  - **Three declared states**: generated (**W7**), generating (a `secondary`
    "Generating..." badge beside the label and one muted line — **W8**), and
    unavailable (one quiet line — **W9**), which a failed dashboard request
    degrades to as well. A fourth *rendering* — what the card shows while the
    page's query is in flight — is not a state the wire produces; wireframe
    gap 9 anticipates it, and ITER18-004 Phase 16 draws it as three pulsing
    bars in the shape of the prose that is coming (`dashboard-summary-loading`,
    `aria-busy`, with the sentence kept as `sr-only` text). **Not a live
    region**, for the same reason the body is not one: it would read out on
    every load of the page every sign-in lands on.
  - The generated body splits the summary on blank lines into real `<p>`
    elements (**W7**'s "one or more prose paragraphs"), with
    `whitespace-pre-line` for the single newlines inside one. Never clamped,
    never truncated.
  - The key-stats footer (`SummaryKeyStats`, a `dl` of four `dt`/`dd` pairs)
    renders in the generated state only (**W10**), showing a count of zero
    rather than dropping a column and an em dash for an unrated day. It is
    `grid-cols-2 sm:grid-cols-4` — the wireframe's single row from `sm` up, a
    2×2 block below it, because four columns in a card at 375 px is what
    **W3**'s overflow rule exists to prevent (wireframe gap 14).
  - **W9's wording drops its cause clause.** The wireframe reads "No summary
    today — AI summaries are not configured", but *unavailable* also covers a
    day that simply has no summary yet, which is the ordinary case; the card
    names no cause it cannot know and keeps the reassurance verbatim
    (wireframe gap 13).
  - **Regenerate (W6) sits outside all three state branches** and is usable in
    every one of them whenever a summary is not already on its way, including
    *generating* — the card's read on load cannot move a summary out of
    `pending` when the AI is unconfigured or failing. The card never *posts* it
    automatically; its read on load is the only request it makes for itself. It
    is disabled while its own regeneration or that read is in flight — where it
    carries `aria-busy`, and its spinner respects `prefers-reduced-motion` — and
    while there is no anchor day to post to. That second case is the page's first load **and** a dashboard
    request that failed, where **W9** is drawn beside a control that cannot be
    used: the day to regenerate is the server's today in the user's configured
    zone, and posting the browser's would regenerate the wrong day for anyone
    whose zone differs. Recovering a failed request is a *retry*, not a
    regeneration, and belongs to Phase 16.
  - **It also refuses a day the anchor has outlived.** The query has one fixed
    key and the app-wide five-minute `staleTime`, so a dashboard left open and
    focused across local midnight would keep yesterday's anchor were nothing
    scheduled for the boundary — which is what `useAnchorDayRefresh` now is
    (see below). This check predates it and stays: a **write** keyed on a stale
    anchor would rewrite yesterday's summary under a page headed "Today", and
    the refresh is one more thing that can fail to arrive. The card
    compares the anchor against the wall clock in the zone the payload itself
    names and declines rather than guessing — leaving the control disabled
    until the query refetches, exactly as before the first load arrives. The
    check is `isAnchorStillToday` in `src/lib/dashboard-anchor.ts`, and the day
    it compares is **`date-utils.localDateIn`'s** — the one function in the app
    that resolves an instant to a calendar date in a named zone. That includes
    its answer for a zone the browser does not recognise, which resolves in the
    browser's own zone (ITER18-004 Phase 18). The card used to catch the throw
    and trust the anchor instead; the cost of one answer is accepted — for an
    unparseable zone whose date the browser disagrees with, Regenerate stays
    disabled rather than posting a day it cannot confirm. **That window can
    outlast the browser's own midnight.** `msUntilNextAnchorDay` falls back to
    the browser's zone too, but the two do not share a boundary there: the
    refresh waits for the browser's midnight *after `anchor.date` plus one*,
    not the next browser midnight, and nothing re-renders the card in between
    (a focus refetch returning the same payload does not either). So the
    control can stay disabled for up to about a day after the browser's date
    first matches the anchor, until the scheduled refresh brings the next one.
    The branch needs a browser whose tzdata lacks a zone the server knows, and
    aligning the scheduler with the check is recorded as a follow-up rather
    than done here.

    Two details of that check are worth knowing, because both are easy to get
    subtly wrong. `localDateIn` builds `YYYY-MM-DD` from
    `Intl.DateTimeFormat().formatToParts`, **not** from `format`: which
    separator a locale renders is CLDR data rather than a guarantee, so relying
    on `en-CA` to yield dashes would disable the control on a current anchor
    wherever it does not. And the check runs **inside the click handler** as
    well as during render — the disabled state is computed while React renders,
    and a dashboard left mounted across midnight need never render again, so
    the render-time check alone would leave an enabled button closing over
    yesterday's date.
  - **The body is deliberately not an `aria-live` region.** Its first content
    change is "loading" giving way to prose, so marking it live would read the
    whole AI summary aloud unbidden on the post-sign-in default page. The
    change worth announcing — the regeneration the reader asked for — already
    announces itself through the toast, which is a live region.
  - **Writes that change the summary invalidate `homeDashboardKeys.all`.** The
    invalidation belongs to the mutation, not to the card: regenerating from the
    journals view leaves the dashboard just as stale as regenerating from the
    dashboard does. `useRegenerateDailySummary` does it, and so does **every**
    journal writer through the shared `REFRESH_HOME_DASHBOARD` filter — the
    summary's counters are counts of the day's journals and events, and the
    agenda reads the same day's event journals with their tags and
    participants. It is every writer rather than a chosen few because deciding
    per mutation which payload fields it touches would need redoing each time a
    section lands, and the list is enumerated by a table-driven test so the
    contract cannot quietly lose one. **Task writes do too, since ITER18-004
    Phase 14**, which is the phase whose section reads them: the tasks section
    embeds a task's text, its due journal and its contacts, and is filtered by
    its status, so every task refresh in `lib/api/tasks.ts` carries
    `REFRESH_HOME_DASHBOARD` — **except `refreshTaskJournalLinks`**, because the
    section lists tasks by their *due* journal and draws no intermediate ones.
    The same narrowness `journalKeys.lists()` is named with. Contact writes do
    not yet, and are owned by the phase whose section reads them.
  - **What that invalidation does not fix.** The backend marks a summary stale
    *asynchronously*, through the outbox and `SearchIndexerConsumer`. The
    dashboard is not mounted while a journal is edited, so its query is
    inactive: it is marked stale and re-read on the next mount, by which time
    the consumer has normally run. Underneath that sit two backend defects no
    client invalidation can close — moving a journal off a day never marks that
    day's summary stale (the consumer reloads the journal after the write and
    sees only its new date), and deleting a journal marks nothing stale at all
    (the `JournalDeleted` payload carries no date). Both are recorded as
    follow-ups in the iteration document.
- **Section semantics**: `DashboardSection` wraps each card in a
  `<section aria-labelledby>` whose `h2` is `sr-only`, with the visible title
  supplied by the card header (**W4**). Hiding the heading rather than dropping
  it gives the page real landmarks to jump between without drawing the title
  twice.
- **Section cards**: `AgendaCard`, `TasksCard` and `UpcomingDatesCard`
  (**W11**, **W21**, **W30**) each supply their wireframe copy to the shared
  `DashboardSectionCard` shell, which draws the icon chip, title, description,
  a labelled `<ul>` for the entries and the empty state. The list is rendered
  whether or not it has entries, and deliberately **not** `empty:hidden`: a
  `display:none` list is out of the accessibility tree, and **W4** asks for a
  labelled list per section regardless. Empty states reuse `WidgetEmptyState`,
  which is already **W29**'s idiom — a centred muted icon over one line that
  reads as a good outcome rather than an error. The shell also takes an
  optional `placeholder`, drawn *instead of* the empty line while a section
  holds no entries for some reason other than there being none — the query is
  still in flight, or the section is `unavailable` — so "nothing scheduled" is
  never a false claim. It is ignored once there are entries. A second optional
  slot, `footer`, is drawn *after* the list **and** after whichever of the two
  empty renderings applied: it is where a section hangs something that is not
  an entry, and it has to survive an empty section, because "nothing scheduled
  today" says nothing about what a footer is for. The agenda's tomorrow
  disclosure is its only user so far.
- **Keyboard and long content** (**ITER18-004 Phase 16**):
  - **Tab order is document order**, asserted across the whole assembled page
    rather than per card: Regenerate, then each agenda entry and the tomorrow
    disclosure, then each task row's action and its due-journal link, then each
    contact date. No element carries a positive `tabIndex`, which is the thing
    four independently-authored sections get wrong one at a time.
  - **A withdrawing show-more hands focus on** (`focusRevealedRow` in
    `src/lib/dashboard-focus.ts`). **W28** and **W32** describe one control, so
    the button unmounts when pressed — and an unmounted focused element drops
    focus to `<body>`, returning a keyboard user to the top of the document to
    re-traverse the page for the rows they just revealed. Focus goes to the
    first revealed row's own first control instead. It reads the list rather
    than holding a ref per row because the shell owns the `<ul>`, which is why
    `DashboardSectionCard` takes an optional `listRef`.
  - **Free text carries `break-words`** — agenda title, location and tag names;
    task text, due-journal link and contact names; contact name and custom date
    type; the summary's paragraphs. `min-w-0` is on nearly every element in
    these rows and does **nothing** here: it lets a flex item shrink below its
    content, and an unbreakable word is not shrinkable. Without it a single
    50-character unbroken token took the page to 613px at a 375px viewport,
    measured by the e2e that now guards it. The RTL suites pin the *contract*
    (a wrapping utility is present, via `expectWrapsLongWords`) because jsdom
    computes no layout; the e2e measures the outcome.
  - **Exactly two things on the page write**, and the page suite asserts it
    rather than assuming it: no non-`GET` request on load, one `PATCH` when a
    row is ticked, one `POST` when Regenerate is pressed. The summary card is
    one plausible-looking edit away from firing the regenerate endpoint the
    moment it sees `generating`, on the page every sign-in lands on.

- **The read expires at the anchor day's end** (**ITER18-004 Phase 16**,
  inherited from Phase 3): the page calls `useAnchorDayRefresh(data?.meta.anchor)`
  once, which schedules `invalidateQueries(homeDashboardKeys.all)` for the next
  midnight **in `meta.anchor.timezone`**.
  - **Why the page and not each card.** Every card reads the same query key, so
    four schedulers would be four timers invalidating one query. Which day the
    page is showing is the one thing here that is the page's, not a section's.
  - **Why a boundary and not an interval.** An interval refetches a page nobody
    is watching all day and still arrives late at the one moment that matters.
    The zone is the anchor's own, because the browser's midnight is a different
    instant for anyone whose configured zone is not their machine's.
  - **The arithmetic is `zonedMidnight`'s** (`src/lib/date-utils.ts`), through
    the pure `msUntilNextAnchorDay` in `src/lib/dashboard-anchor.ts`. Adding
    twenty-four hours to the anchor day's own midnight is the tempting version
    and it is wrong twice a year — an hour late going into DST, an hour early
    coming out — which is what the Sydney spring-forward and fall-back cases in
    `dashboard-anchor.test.ts` pin.
  - **An anchor already in the past is due at once**, which is what a payload
    cached across midnight looks like, and it terminates: the effect is keyed on
    the anchor, so a refetch returning the same day schedules nothing further.
    A **malformed** anchor schedules nothing at all — the arithmetic would be
    `NaN` and `setTimeout(NaN)` fires immediately rather than never, which is
    why the helper returns `number | null` rather than a bare number.
  - **A consequence for tests**: a fixture anchor dated in the past is *stale*,
    so mounting the page costs a second request. `page.test.tsx`'s
    request-counting tests freeze the clock on the fixture's anchor day
    (`freezeOnTheAnchorDay`); the rest keep the real clock, since the extra read
    changes nothing they assert.

- **A section that throws does not blank the page** (**ITER18-004 Phase 16**):
  every card is `DashboardSectionBoundary` wrapping its own body, with a
  fallback of that section's card shell showing its unavailable state
  (`DashboardUnavailableSection`, or the summary's own frame carrying **W9**).
  - **Why a boundary and not more guards.** Each card guards the field it reads
    and each recorded the same limit: nothing guards a malformed entry *inside*
    the list, and a component that throws out of render takes its whole React
    tree with it — so one bad row used to blank the header, the summary and the
    other two sections. The specification's independence claim has to survive a
    section that breaks its contract, not only one that reports itself
    unavailable.
  - **The guards stay in front of it.** They are cheaper and quieter: React
    reports every error a boundary catches to the console, and a payload shape
    already known and handled should not be reported as a defect. The boundary
    is for what the guards could not foresee.
  - **The fallback is a whole card**, not a bare line: a broken section has to
    keep reading as a section — header, description and labelled list (**W4**) —
    or the page looks like it lost one. The summary's fallback drops the
    Regenerate control, because the day it posts is read from the very payload
    that could not be drawn ("a wrong date is worse than none").
  - **It does not latch.** `resetKey` carries the query's `dataUpdatedAt` and
    `errorUpdatedAt`, so the window-focus refetch and the anchor-day refresh
    each give a section another chance. It is consulted **only** while an error
    is held, so the ordinary path never remounts and a card's expansion state
    survives every refetch.
  - **A class component, and no new dependency.** `getDerivedStateFromError`
    still has no hook equivalent; `react-error-boundary` would buy resets and
    retry callbacks this page has no use for, since **W9** is explicit that
    there is no retry control.

- **Section loading and unavailable states** (**ITER18-004 Phase 16**, wireframe
  gap 9, which depicts neither): `DashboardSectionPlaceholder` is what a section
  passes to the shell's `placeholder` slot, and it owns both. Three cards faced
  the same three-way choice and each shipped one muted line for two of the
  answers; the sentences differ per section and stay with the card, but the
  *shape* of the two states is a property of the page.
  - **Pending** draws `DashboardSectionSkeleton`: a run of three pulsing rows in
    the same bordered, accent-barred shape the sections really draw. Deliberately
    **not** `ui/loading.tsx`'s `ListSkeleton`, which is avatar-led and so
    describes the upcoming-dates rows while mis-describing the other two — a
    skeleton is a promise about what is arriving.
  - **Unavailable** draws `WidgetEmptyState` with one shared `CloudOff` icon over
    the section's own sentence. The icon is shared on purpose: it makes
    *unavailable* one recognisable state rather than three, and the sentence
    beside it already names which section is missing. No retry and no alert, per
    **W9** and per the page's rule that exactly two things here write — recovery
    is the window-focus refetch.
  - **The skeleton is `aria-busy`, not a live region.** Four mount at once on the
    post-sign-in page, and `role="status"` would announce four loading sentences
    to a reader who asked for none. The sentence the quiet line used to show is
    kept as `sr-only` text — there to be found, not read out — and the bars are
    `aria-hidden`.
  - **The test ids survive the change** (`<section>-loading`,
    `<section>-unavailable`). Phase 16 replaced the rendering, not the handle, so
    the cards' suites and the e2e keep reaching the states the way they did. Each
    card's own suite asserts that *it* reaches the shared treatment, which the
    sentence alone cannot show — Phase 15's lesson that a criterion a shared
    shell satisfies is satisfied accidentally until the owning section says so.

- **Agenda card**: `AgendaCard` (**W11**–**W18**) reads `useHomeDashboard()`
  itself and maps `agenda.data.entries` to one `AgendaEntryRow` each, **in the
  server's order** — all-day first, then timed ascending by start instant is
  the backend's rule (`order_agenda_entries`) and is pinned there, so the card
  does not re-sort. Ready-and-empty draws the **W29** line (wireframe gap 1);
  pending draws the row skeleton and unavailable its own centred line
  (`agenda-loading`, `agenda-unavailable`, both `DashboardSectionPlaceholder`'s
  — see below), so the three cannot be confused. A dashboard request that
  fails outright has no envelope at all and reads as unavailable.
  - **`TomorrowDisclosure`** (**W19**, **W20**) hangs off that `footer` slot,
    shut until asked. It is drawn **only on a ready agenda**, and guarded on
    the two fields it reads rather than on the section — a formattable
    `tomorrow.date` (`isIsoCalendarDate`) and an `entries` array. The type
    promises both on every ready agenda, but a payload that broke either threw
    out of render and took the whole page with it: the specification's
    *"sections render independently"* has to survive a section that breaks its
    contract, not only one that reports `unavailable`. Note what the guard is
    **not**: blanket protection against an arbitrarily malformed section wants
    an error boundary around the section, which is Phase 16's scope. Checking
    fields one at a time as each new bad shape is found is how a guard ends up
    protecting against the last failure rather than its class. The label is
    `formatIsoWeekdayDate(tomorrow.date)`, **the server's** local tomorrow
    parsed as a local calendar date; computing `anchor + 1` in the browser
    would be a second opinion about what tomorrow is, and a wrong one in any
    zone behind UTC. The count is `formatEventCount(entries.length)`, cancelled
    entries **included**, because the panel shows them (**W18**) and a count
    that disagreed with what it opened onto would be worse than none. Expanding
    maps the same `AgendaEntryRow` into a `ul` labelled "Tomorrow's agenda", so
    the two days can never drift apart in form; a clear tomorrow keeps its row,
    counts `0 events`, and opens onto `WidgetEmptyState`'s single line. The
    trigger is a real button over a `role="region"` named by `aria-labelledby`
    back at it, and the accessible name is the whole sentence — *"Tomorrow —
    Saturday, 1 August, 2 events"* — so nobody has to open it to learn whether
    it was worth opening. **Leave `aria-expanded` and `aria-controls` to
    Radix.** `CollapsibleContent` stays in the DOM but `hidden` while shut, and
    Radix withholds `aria-controls` until it opens: a region out of the
    accessibility tree is not one the button meaningfully controls, and writing
    the attribute anyway overrides that judgement to say something less true.
    E2E must gate its clicks on `aria-expanded` rather than the panel's
    visibility, which is a rendering of the state rather than the state.
  - **`AgendaEntryRow`** is a pure function of one payload entry, shared by
    today's list and the tomorrow disclosure: a bordered row with a left accent bar keyed
    to `calendar_color` by inline style (a runtime hex value Tailwind cannot
    class), `bg-chart-1` when the calendar has none (**W17**); the title as a
    `Link` to `/journals/{id}` behind a calendar glyph (**W14** — the second,
    type glyph is not drawn: the payload carries no journal types, wireframe
    gap 16); `formatClockRange` in `src/lib/agenda-display.ts` writes the
    clock values as `HH:MM – HH:MM` in `tabular-nums`, the event's own wall
    time as the calendar views render it, with `· location` beside it
    (**W13**), or an uppercase **ALL DAY** marker in its place (**W12**); tags
    as `outline` badges with the tag's colour on border and text (**W15**);
    and `AgendaParticipantStack` (a mapping onto the shared
    `ContactAvatarStack`) — up to three
    `ContactAvatar`s ringed in the
    background colour, then a `+N` whose accessible label names the hidden
    participants (**W16**, gap 18). A cancelled entry is dimmed, its accent
    muted, its title struck through and badged **CANCELLED** in visible text
    (**W18**), so it never reads as still happening and assistive technology
    gets the same signal without extra ARIA. `nameParts` in
    `src/lib/contact-names.ts` splits a display name for the avatar's initials
    and is shared with `JournalTaskRow`.
- **Upcoming-dates card**: `UpcomingDatesCard` (**W30**–**W32**) reads
  `useHomeDashboard()` itself and maps `upcoming_dates.data.dates` to one
  `UpcomingDateRow` each, **in the server's order** — date ascending, then
  contact importance descending, is the backend's rule (ITER18-004 Phase 11),
  and the payload deliberately publishes none of the importance signals it
  ranked by, so the card *could not* reproduce that order even if it tried.
  **The cap of three lives here and nowhere else** (**W32**, wireframe gap 3):
  the server sends the whole window with its `total`, the card draws three, and
  the centred `link`-variant show-more reveals the remainder **in place** from
  data already held — asserted against the request count, not only the DOM,
  because a card that refetched would still look right on screen. The button
  names the whole list rather than the hidden count, as **W32** writes it — and
  counts that list itself rather than reading the section's `total`, so the
  button's gate and its name are one quantity, the same one `TasksCard` reads
  (ITER18-004 Phase 18). Ready-and-
  empty draws the **W29** line (wireframe gap 2); pending and unavailable each
  draw their own treatment through `DashboardSectionPlaceholder`
  (`upcoming-dates-loading`, `upcoming-dates-unavailable`). The
  `dates` array is guarded with `Array.isArray` for the same reason the agenda
  guards its `tomorrow`, and with the same limit: this protects the one field
  the card reads, not an arbitrarily malformed section.
  - **`UpcomingDateRow`** is a pure function of one payload row, with **no
    clock**, and that is load-bearing rather than convenient. `occurs_on` is a
    calendar day the server resolved in the user's configured zone and
    `days_away` counts from the window's first day in it, so both are rendered
    as given: deriving either would consult the *browser's* zone and answer a
    day out near midnight, which `UpcomingDateRow.timezone.test.tsx` pins under
    the repo's pinned-zone jest environment. The row draws a ringed
    `ContactAvatar` (initials via the shared `nameParts`), the contact's name as
    a `Link` to `/contacts/{id}`, a colour-coded `outline` type badge, the
    occurrence via `formatIsoWeekdayDate`, and a right-aligned bordered chip in
    `tabular-nums` (**W31**). A `observed_for_leap_day` row says so in a muted
    aside, because a 29 February date shown on the 28th would otherwise read as
    a quietly wrong day.
  - **The wording lives in `src/lib/upcoming-dates-display.ts`**, beside
    `agenda-display` and for the same reason: two of these are product rules
    rather than formatting, and a pure function can be asserted without a DOM.
    A **custom** date is shown under the name its owner gave it and never under
    the word "custom", the database's word for it. The derived count is shown
    only where the stored precision produced one — `years === null` suppresses
    it and **zero does not**, because a first birthday turns 0. Both the label
    and colour maps are `Record`s over `ImportantDateTypeEnum`, so a date type
    added to the backend is a compile error rather than a blank badge. Two
    deliberate divergences from **W31** are recorded in the wireframe: the
    anniversaries are named in full rather than both shortened to
    *"Anniversary"*, and the occurrence reuses `formatIsoWeekdayDate` rather
    than a formatter differing from it by one comma.
- **Tasks card**: `TasksCard` (**W21**–**W27**) carries an *All lists* link
  to `/tasks` in its header, through the shell's `headerLink` copy, so the
  unavailable fallback (which spreads the same `TASKS_SECTION`) keeps it too.
  It reads `useHomeDashboard()`
  itself and maps `tasks.data.tasks` to one `DashboardTaskRow` each, **in the
  server's order** — overdue tasks first, oldest first, then by placed day
  soonest first, ties broken by task id, is the backend's rule
  (`select_upcoming_tasks`), so the card does not re-sort. **The cap of five lives here and
  nowhere else**: the server sends the whole seven-day window with its `total`
  and caps nothing, so the centred `link`-variant show-more (**W28**,
  ITER18-004 Phase 15) reveals the remainder **in place** from data already
  held — asserted against the dashboard endpoint's request count, not only the
  DOM, because a card that refetched would still look right on screen. The
  button names the count **off the list itself** rather than off the section's
  `total`: the wire says the two are equal, `useUpdateTask`'s optimistic
  removal already re-derives `total` from the list's length for that reason,
  and the button should name what pressing it reveals. (`UpcomingDatesCard`
  answers the same question the other way — `total` with the length as
  fallback — which is invisible for any conforming payload; recorded as a
  follow-up rather than changed outside its phase.) **Expansion is component
  state**, neither persisted nor in the URL, which is what makes the next load
  five rows again rather than something to clean up; and the button
  **withdraws** once everything is shown rather than becoming a *Show less*,
  as **W28** describes one control. Ready-and-empty draws the **W29** state the
  wireframe does draw for this section — a decorative `lucide-circle-check`
  over one muted line, reading as a good outcome — while pending and
  unavailable each draw their own treatment through
  `DashboardSectionPlaceholder` (`tasks-loading`, `tasks-unavailable`), so the
  three cannot be confused. The `tasks` array is guarded with
  `Array.isArray` for the same reason the agenda guards its `tomorrow`, and
  with the same limit.
  **A list surfaced through its journal is one row** (**W34**, ITER21-005
  Phase 8): the card draws `groupDashboardEntries`' entries
  (`lib/dashboard-task-entries.ts`) — a task, or every task carrying a
  `surfacing_journal` grouped by its list at its first task's place — and the
  cap of five counts **entries**; the show-more still names every task held.
  `DashboardListRow` draws the list, *"List for ‹journal› · n open"* and the
  placed-day chip coloured by the journal, and expands through the shadcn
  `Collapsible` (as `TomorrowDisclosure` does) into the first five tasks with
  `DashboardTaskCheckbox`es (the Done button's `useUpdateTask` write) and
  *"‹n› more on the list"*. Ticking one moves focus to the next checkbox, else
  the previous; ticking the last asks the card (`focusNeighbourRow`) to focus
  the next row, else the previous, else the card's header link, before the
  row leaves. A failed tick (any row's, not only a list's) is put back by the
  server's order as it stood before the first of the overlapping removals:
  each removal records it, taking it from a removal still in flight against
  the same cache entry when there is one (`restoredRowIndex`). No field could
  stand in for it — a surfaced list's place among the day's rows and its
  tasks' order within the list travel in none — so a failed task stays in the
  row's first five and the row does not move. `surfacing_journal` is
  optional on `HomeDashboardTask` until the payload sends it (Phase 9).
  - **The cap and the inline write meet at the show-more.** Ticking a row
    changes the very list the cap is measured against: six rows collapsed
    become five and the button withdraws, promoting the sixth into view; an
    expanded list stays expanded and the button does not return to offer rows
    already on screen. Neither follows from either phase alone, so both are
    pinned in `TasksCard.test.tsx` against a fetch mock that applies the tick
    too — a mock that kept serving the original list would put the row back and
    the test would be about the fixture rather than the card.
  - **`DashboardTaskRow`** is a pure function of one payload row, with **no
    clock and no query**, for the reason `UpcomingDateRow` is: `days_away`
    counts from the window's first day and `due_journal.date` is a calendar
    day, both resolved by the server in the user's configured zone, so both are
    rendered as given — pinned in `DashboardTaskRow.timezone.test.tsx` under
    the repo's pinned-zone jest environment. It draws the row idiom
    `AgendaEntryRow` and `JournalTaskRow` share (**W22**), the commitment as a
    prominent **non-link** line (**W23** — a task has no detail route), the
    colour-coded due chip (**W25**, a `<time>` whose `dateTime` carries the
    day the server placed the task on even where the words read `Today`), the
    *"On ‹list›"* and *"Due in ‹journal›"* links (**W26**)
    and each linked contact as a `ContactAvatar` beside their `name` (**W27**;
    note `name`, not the journal surface's `display_name` — a known divergence
    recorded on the wire). Zero contacts renders nothing at all. The task's
    icon (`TaskIconMarker`) sits before the text and its flag
    (`TaskFlagMarker`) first in the right-hand cluster, as on the journal and
    list rows; the payload's `flagged` and `icon` are required on
    `HomeDashboardTask`. They are shown, never edited, here.
  - **List tasks and the placed day** (ITER21-004 Phase 2, wireframe gap 24).
    `HomeDashboardTask` carries `task_list` and `overdue`, which the wire
    has sent since ITER21-001 Phase 15. The chip's day is `placedDay` — the
    window's first day (`tasks.data.window.start_date`, handed to the row
    by the card) moved on by `days_away` — so a list task with only a due
    date, a task due in a journal under way and an overdue task (negative
    `days_away`) are all dated by one rule without a clock. `rowTone` picks
    the bar and chip together: destructive when overdue, keyed to the due
    journal when there is one, neutral otherwise — literal classes only. A
    list task draws *"On ‹list›"* linking `/tasks/{id}` (`TaskListLabel`, 44px
    tall on phones), an overdue one a destructive **Overdue** badge whose wording is
    `OVERDUE_MARKER` from `lib/task-display`, shared with the list page.
  - **The action arrives as a slot**, mounted by the card rather than by the
    row. It is the one thing here that writes, so keeping it outside is what
    lets the row stay pure and be asserted without a query client;
    `taskTextId(taskId)` in `lib/dashboard-tasks-display` is how the two ends
    agree on the id the action group is described by without either handing it
    to the other.
  - **`DashboardTaskActions`** (**W24**) is the one control on the dashboard
    that mutates anything besides the summary's Regenerate: an `outline`
    `size="sm"` **Done** with a check icon, wired to `useUpdateTask` and
    guarded by `useTaskWriteInFlight`, with `aria-busy` on the group rather
    than the pressed button (ITER18-001 Phase 17's decision 8b). Its wording is
    `MARK_DONE` from `lib/task-display`, shared with the journal row so the two
    surfaces cannot name the same button two ways. Delete and retarget are
    journal-only (wireframe gaps 8 and 10).
  - **The optimistic update is a *removal*, in a path of its own.** The
    section's entry condition is *not done* and its rows carry no `status`, so
    a status change out of not-done takes the row out of the **list** and drops
    `total` with it. `useUpdateTask` cannot reuse `patchCachedTask` for this —
    that machinery is written for JSON:API payloads whose task resources sit at
    `data` or `data[]`, where the dashboard's rows are nested at
    `data.attributes.tasks.data.tasks` under a different key — so
    `removeTaskFromDashboards` / `restoreTasksToDashboards` are a separate pair.
    **Done and cancelled both remove**, because both are absent from the
    section for the same reason and this hook is shared with the journal
    surface; **not done adds nothing**, because whether a reopened task falls in
    the window is a question only the server's zone can answer. The rollback
    re-inserts **one row, in the position the section's own order gives it** —
    soonest first, ties broken by task id — and never a snapshot of the whole
    array. Two rows ticked in succession share a cache entry, so restoring the
    pre-first-write list would silently resurrect the second; and the index a
    row was *removed* from is no better, because the other in-flight removal
    has already shortened the list it was measured against. Both were found by
    review, in that order. **Only the last task write standing refetches**
    (`isLastTaskWrite`), for the third instance of the same problem: a refresh
    fired while another write is in flight answers from a server that has not
    processed it, and puts the row that write removed back on screen.
  - **The wording and colour rules live in `src/lib/dashboard-tasks-display.ts`**,
    beside `agenda-display` and `upcoming-dates-display`. `showAllDueLabel`
    writes the show-more out as *"Show all 7 tasks"* (**W28**, reworded in
    ITER21-004 Phase 2 because an overdue task is not due this week) and
    is its own function rather than `showAllLabel` parameterised, because
    **W28** and **W32** are two sentences rather than one with a slot.
    `dueChipLabel` reads `Today`, `Tomorrow`, then
    `formatIsoShortWeekdayDate` (**W25**) — it stops
    at tomorrow where the dates chip counts on, because a task is due on a day
    the user has a journal for and past tomorrow the day itself is the more
    useful thing to be told. `dueAccentClassName` and `dueChipClassName` take
    the same index off `due_journal.id` over five **literal** `bg-chart-*` /
    `border-chart-* text-chart-*` strings, because Tailwind emits only what it
    can see in the source and a composed `bg-chart-${n}` draws no bar at all —
    wireframe gap 22 records why the id is what they are keyed to.
- **Navigation**: the sidebar carries a top-level **Home** link to `/`
  (`nav-link-home`), a deliberate addition to the wireframe, which shows only
  the header logo link (wireframe gap 4). It is a plain link rather than a
  collapsible section because the specification makes the dashboard the
  post-sign-in default, and a section that folded away its only item would be a
  worse affordance. `isActiveLink` matches `/` **exactly**: every path starts
  with `/`, so a prefix rule would otherwise mark Home current on every page
  in the app. Other links match on whole path segments (`isInSection`), so
  `/tasks/1` is not current on `/tasks/12`.

## Outdoor Logbook Overview Page

The Outdoor Logbook overview page (`src/app/journals/outdoor-logbook/page.tsx`)
is a dedicated route under the journals experience with its own sidebar entry
under Journals (not a calendar/list view-mode toggle). It is the shared shell
for outdoor logbook review and reporting: it hosts the incomplete outdoor
activities review, and the dashboard widgets (upcoming activities, checked-out
gear, recent totals, templates done) slot in alongside it (ITER16-003).

### Incomplete Outdoor Activities Review

- **Component**: `src/components/journals/IncompleteOutdoorActivitiesList.tsx`
  — a card listing each flagged journal with its title (linking to the journal
  detail), date range, type icon badges (reusing `JournalTypeBadges`), one
  reason badge per matched rule, and a dismiss/un-dismiss control.
- **API adapter**: `src/lib/api/incomplete-outdoor-activities.ts` — TanStack
  Query hooks over `GET /api/journals/incomplete-outdoor-activities` and the
  dismiss/undismiss action POSTs. Dismissing optimistically removes the entry
  from the default list and offers an Undo toast action.
- **Show dismissed**: a labelled switch refetches with
  `include_dismissed=true`; dismissed rows render muted with an Un-dismiss
  button, giving a durable un-dismiss affordance (dismissed entries are
  otherwise excluded from the review).
- **Accessibility**: semantic `ul`/`li` list, per-row `aria-label`s on the
  dismiss/un-dismiss buttons (including the journal title), a `Label`-linked
  switch, and semantic colour tokens throughout.

### Dashboard Widgets

- **API adapter**: `src/lib/api/outdoor-dashboard.ts` — a single TanStack
  Query hook (`useOutdoorDashboard`) over the singleton
  `GET /api/journals/outdoor-dashboard` resource. All dashboard widgets call
  the same hook and share one query key, so concurrent mounts dedupe into one
  fetch; the adapter types all four dashboard sections (upcoming activities,
  checked-out gear, activity totals, templates done).
- **Upcoming activities**: `src/components/journals/UpcomingActivitiesList.tsx`
  — a card listing the next 30 days of outdoor activities and planning events
  (soonest first, capped at 10 server-side), each with its title (linking to
  the journal), date range, and type icon badges. Planning entries show the
  Outdoor Planning badge; activity entries show their raw subtype badges
  (dependency-added rows included, matching the incomplete review), falling
  back to the generic Outdoor Activity badge for subtype-less journals.
- **Recent activity totals**: `src/components/journals/ActivityTotalsTable.tsx`
  — a card with an accessible table of outdoor activity counts by effective
  journal type over the rolling last-30-day and last-365-day windows shown
  together (sr-only caption, `scope='col'`/`scope='row'` headers, missing
  window counts rendered as an explicit `0`).
- **Checked-out gear**: `src/components/journals/CheckedOutGearList.tsx` — a
  card listing the gear the user has out right now (longest out first, the
  backend's ordering), each with its name and a "Checked out since {date}"
  line. Rows are **informational text with no link**: there is no per-gear-item
  page, and the spec only requires the item and its checkout date. See
  [Database Design](./database-design.md) for the "checked out" definition.
- **Templates done**: `src/components/journals/TemplatesDoneList.tsx` — a card
  grouping the templates referenced by the user's abseiling activities by
  template type (type-sorted `h4` headings, each labelling its own list), with
  a per-template done-count rendered as readable text ("Done 2 times"). Each
  template links to `/settings#templates`, matching the durable template
  reference on journal detail (`TemplateReference.tsx`) — there is no
  per-template route. Template types reuse `TYPE_LABELS` where they overlap the
  journal type enum, falling back to a capitalised raw value for `abseiling`.
- **States**: every widget owns its loading skeletons, destructive error
  alerts, and empty states, mirroring the incomplete review.

## Related Documents

- [Architecture Overview](../architecture.md) - High-level system architecture and frontend principles
- [AI Guidelines](../../AGENTS.md) - Frontend development standards and guidelines
- [Technology Stack](./technology-stack.md) - Frontend technology choices and frameworks
- [Domain Architecture](./domain-architecture.md) - Domain patterns for frontend integration
- [API Design](./api-design.md) - API integration patterns for frontend
- [Testing Strategy](./testing-strategy.md) - Component testing patterns and accessibility testing
- [Deployment Guide](./deployment-guide.md) - Frontend deployment configuration and Docker setup
