'use client';

import { useCallback } from 'react';
import type { Route } from 'next';
import { usePathname, useSearchParams } from 'next/navigation';
import { isInSection } from '@/lib/is-in-section';

/** Matches a tag link, e.g. `/journals?tag=<id>`. */
const TAG_LINK_PATTERN = /^(\/contacts|\/journals)\?tag=(.+)$/;

/** The path itself, with or without a trailing slash. */
function isExactly(pathname: string, path: string): boolean {
  return pathname === path || pathname === `${path}/`;
}

/**
 * Determines if a given href matches the current pathname for active link highlighting.
 *
 * The tag-filterable list roots (`/contacts`, `/journals`) match exactly rather
 * than by prefix: when a `?tag=` param is present the plain "All" link is NOT
 * active — the tag-specific item is instead. *All lists* (`/tasks`) is exact
 * too, so a list's own entry is the one marked on its page; the archived lists
 * page, reached from `/tasks`, marks it as well. Everything else
 * matches its section on whole path segments, so `/tasks/1` is not marked on
 * `/tasks/12`.
 */
function isActiveLink(
  href: Route,
  pathname: string,
  searchParams: URLSearchParams
): boolean {
  if (href === '/contacts' || href === '/journals') {
    const isOnList = pathname === href || pathname === `${href}/`;
    return isOnList && !searchParams.has('tag');
  }
  if (href === '/tasks') {
    return isExactly(pathname, href) || isExactly(pathname, '/tasks/archived');
  }
  if (href === '/integrations') {
    return isExactly(pathname, href);
  }
  return isInSection(pathname, href);
}

/**
 * Builds the active-link predicate for navigation links: the sidebar's
 * sections and the tag trees, which also render in the phone Tags sheets.
 */
export function useActiveLinkCheck(): (href: Route) => boolean {
  const pathname = usePathname();
  const searchParams = useSearchParams();

  return useCallback(
    (href: Route) => {
      const tagLink = TAG_LINK_PATTERN.exec(href);
      if (tagLink) {
        const [, basePath, tagId] = tagLink;
        const isOnList = pathname === basePath || pathname === `${basePath}/`;
        return isOnList && searchParams.get('tag') === tagId;
      }
      return isActiveLink(href, pathname, searchParams);
    },
    [pathname, searchParams]
  );
}
