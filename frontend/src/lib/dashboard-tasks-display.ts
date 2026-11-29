/**
 * The tasks section's wording, day and colour rules (**W22**, **W25**).
 *
 * A module rather than the component, beside `upcoming-dates-display` and
 * `agenda-display`: both of these are product rules rather than formatting —
 * one decides when a date stops being spoken of relatively, the other decides
 * what a row's colour *means* — and a pure function can be asserted without a
 * DOM.
 *
 * Neither consults a clock, and that is load-bearing rather than tidy. Both
 * values they read were resolved by the server in the user's configured
 * timezone; deriving either from the browser's would answer a day out near
 * midnight in any other zone.
 */

import type { HomeDashboardTask } from '@/lib/api/home-dashboard';
import { formatIsoShortWeekdayDate } from '@/lib/date-utils';
import { addDaysToIsoDate } from '@/lib/future-journals';

/**
 * The palette a row's accent bar and due chip are drawn from.
 *
 * **Literal class names in a tuple, never composed.** Tailwind emits only the
 * utilities it can find in the source, so a `bg-chart-${n}` assembled at
 * runtime produces no CSS at all and the accent draws as nothing at all — a
 * failure that is invisible in review and in every test that does not assert
 * the string. The five are the theme's chart colours, defined for light and
 * dark alike in `globals.css`.
 */
export const CHART_ACCENTS = [
  'bg-chart-1',
  'bg-chart-2',
  'bg-chart-3',
  'bg-chart-4',
  'bg-chart-5',
] as const;

/** One of the five accents, so a composed class name cannot be returned. */
export type ChartAccentClass = (typeof CHART_ACCENTS)[number];

/**
 * The same five colours as a **bordered** chip rather than a filled bar.
 *
 * **W25** draws the chip bordered and colour-coded where **W22** draws the
 * accent as a solid bar, so the two need different utilities from one colour.
 * Written out for the same reason {@link CHART_ACCENTS} is: Tailwind cannot
 * see a class it did not find in the source.
 */
export const CHART_CHIPS = [
  'border-chart-1 text-chart-1',
  'border-chart-2 text-chart-2',
  'border-chart-3 text-chart-3',
  'border-chart-4 text-chart-4',
  'border-chart-5 text-chart-5',
] as const;

/** One of the five chip colourings, for the reason `ChartAccentClass` exists. */
export type ChartChipClass = (typeof CHART_CHIPS)[number];

/**
 * Which of the five colours a due journal takes.
 *
 * **W25** says the chip's colour tracks the accent bar, *i.e.* the due
 * journal, and says in terms that it is **not** a proximity scale — in the
 * wireframe's own sample, `Tomorrow` and `Wed 5 Aug` share a colour while the
 * nearer `Sat 1 Aug` differs. The payload carries no colour for a journal
 * (`due_journal` is id, title and date), so the colour is derived from the one
 * stable thing the row knows about it.
 *
 * Keyed to the id means two tasks due in the same journal read as a pair,
 * which is the grouping the wireframe draws, and it is stable across renders
 * and reloads without the payload having to carry anything new. It is
 * arbitrary *which* colour a journal gets — that is what "sample noise rather
 * than a rule" allows — but not arbitrary that the same journal keeps it.
 *
 * `Math.abs` because an id is only ever positive in practice and `%` on a
 * negative would index off the front of the tuple if that ever stopped being
 * true.
 */
function accentIndex(journalId: number): number {
  return Math.abs(journalId) % CHART_ACCENTS.length;
}

/** The solid accent bar down a row's left edge (**W22**). */
export function dueAccentClassName(journalId: number): ChartAccentClass {
  return CHART_ACCENTS[accentIndex(journalId)] as ChartAccentClass;
}

/**
 * The due chip's border and text colour (**W25**).
 *
 * Derived from the same index as {@link dueAccentClassName}, so the chip and
 * the bar cannot drift apart — which is the whole of what W25 asks of the
 * colour.
 */
export function dueChipClassName(journalId: number): ChartChipClass {
  return CHART_CHIPS[accentIndex(journalId)] as ChartChipClass;
}

/**
 * The id of the element carrying a task's text.
 *
 * The row's action group is *described by* the commitment it acts on rather
 * than each button being given a label long enough to identify it — the
 * arrangement `JournalTaskActions` established, since every row's button is
 * named the same thing. The card mounts the actions and the row draws the
 * text, so the id has to be derivable by both; composed from the task id
 * rather than `useId` for that reason, and unique because a task appears at
 * most once in this section.
 */
export function taskTextId(taskId: number): string {
  return `dashboard-task-${taskId}-text`;
}

/**
 * The bar and chip of a row with no due journal to key a colour to.
 *
 * A list task with a due date: the row still has a day, so it has a chip, but
 * nothing to share a colour with.
 */
const NEUTRAL_TONE = {
  accent: 'bg-muted-foreground/40',
  chip: 'border-border text-muted-foreground',
} as const;

/** An overdue row, drawn as the canvas's overdue row is: destructive. */
const OVERDUE_TONE = {
  accent: 'bg-destructive',
  chip: 'border-destructive text-destructive',
} as const;

/**
 * A row's accent bar and the chip that tracks it (**W22**, **W25**).
 *
 * Every member is a literal, for the Tailwind reason {@link CHART_ACCENTS}
 * records, so no class name here can have been composed.
 */
export interface DashboardRowTone {
  readonly accent:
    ChartAccentClass | typeof NEUTRAL_TONE.accent | typeof OVERDUE_TONE.accent;
  readonly chip:
    ChartChipClass | typeof NEUTRAL_TONE.chip | typeof OVERDUE_TONE.chip;
}

/**
 * Which colour a row is drawn in.
 *
 * Being overdue wins over everything, because it is the one thing on the card
 * a reader must not miss. Otherwise the colour is keyed to the due journal, as
 * **W25** asks, and a row with none is neutral.
 */
export function rowTone(
  task: Pick<HomeDashboardTask, 'overdue' | 'due_journal'>
): DashboardRowTone {
  if (task.overdue) return OVERDUE_TONE;
  if (task.due_journal === null) return NEUTRAL_TONE;
  return {
    accent: dueAccentClassName(task.due_journal.id),
    chip: dueChipClassName(task.due_journal.id),
  };
}

/**
 * The day the server placed the task on, as an ISO calendar day.
 *
 * `days_away` counts from the window's first day (`windowStart`, which is
 * `meta.anchor.date`) to that day, so moving the first day on by it gives the
 * day back without consulting any clock. It is **not** the due journal's date:
 * a task due in a journal under way is placed on today, and a list task with
 * only a due date has no journal at all.
 */
export function placedDay(
  task: Pick<HomeDashboardTask, 'days_away'>,
  windowStart: string
): string {
  return addDaysToIsoDate(windowStart, task.days_away);
}

/**
 * What the due chip says (**W25**): `Today`, `Tomorrow`, then a short
 * absolute form of the placed day.
 *
 * The relative form is decided by `days_away` alone and the absolute one is
 * {@link placedDay}; **neither consults the browser's clock**, which would be
 * right most of the time and wrong in the hours where the answer matters most.
 *
 * The relative form stops at tomorrow rather than continuing into "in 3 days".
 * The upcoming-dates chip beside it does count on, because a birthday is only
 * ever *how far off* it is; past tomorrow the day itself is the more useful
 * thing to be told. An overdue task is never "Yesterday": the marker beside
 * the chip says it is late, and the chip says since when.
 */
export function dueChipLabel(
  task: Pick<HomeDashboardTask, 'days_away'>,
  windowStart: string
): string {
  if (task.days_away === 0) return 'Today';
  if (task.days_away === 1) return 'Tomorrow';
  return formatIsoShortWeekdayDate(placedDay(task, windowStart));
}

/**
 * The show-more's text (**W28**): *"Show all 7 tasks"*.
 *
 * Names the **whole list** rather than the number hidden behind the cap,
 * which is how the wireframe writes it — the useful question is how much there
 * is, not how much is missing. Not *"due this week"*, as the wireframe drew it
 * before overdue tasks joined the card: an overdue task was due before it.
 *
 * Its own function rather than `upcoming-dates-display`'s `showAllLabel`
 * parameterised: **W28** and **W32** are two sentences, not one sentence with
 * a slot, and a helper taking the differing fragment would be one function
 * serving two sections' wording.
 */
export function showAllDueLabel(count: number): string {
  return `Show all ${count} tasks`;
}
