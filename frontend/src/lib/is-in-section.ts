import type { Route } from 'next';

/**
 * Whether the page at `pathname` is `href` or under it, on whole path
 * segments: `/tasks/12` is under `/tasks` but not under `/tasks/1`. Home is
 * exact, since every path starts with `/`.
 */
export function isInSection(pathname: string, href: Route): boolean {
  if (href === '/') return pathname === '/';
  return pathname === href || pathname.startsWith(`${href}/`);
}
