import type { ComponentType, ReactElement } from 'react';
import type { LucideIcon } from 'lucide-react';
import type { Route } from 'next';

/** A row on the More page: a link to a page, or the trigger of a sheet. */
export type MoreDestination =
  | {
      readonly kind: 'link';
      readonly label: string;
      readonly icon: LucideIcon;
      readonly href: Route;
    }
  | {
      readonly kind: 'sheet';
      readonly label: string;
      readonly icon: LucideIcon;
      /** Renders the row it is given as the trigger that opens it. */
      readonly Sheet: ComponentType<{ readonly trigger: ReactElement }>;
    };

export interface MoreGroup {
  readonly title: string;
  readonly items: readonly MoreDestination[];
}
