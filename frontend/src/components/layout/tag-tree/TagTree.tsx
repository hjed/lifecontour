'use client';

/**
 * The hierarchical tag tree shared by the sidebar and the phone Tags sheets.
 *
 * Each row is a link to its namespace's list filtered by the tag, with an
 * expand/collapse toggle for branches. Below the desktop breakpoint every
 * toggle and link is at least 44px tall, so the same tree works by touch.
 */

import { useState, useCallback, type ReactNode } from 'react';
import Link from 'next/link';
import type { Route } from 'next';
import { ChevronDown, ChevronRight, Tag } from 'lucide-react';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import type { TagTreeAdapter, TagTreeNode } from '@/lib/tags/buildTagTree';
import type { TagFilterBasePath } from '@/hooks/useTagFilter';

/**
 * Everything the tree renderer needs to know about a tag namespace: how to read
 * a tag, where its links point, how its test ids are named, and any per-item
 * wrapper (contacts wrap each item in a management context menu).
 */
export interface TagTreeOptions<T> {
  readonly view: TagTreeAdapter<T>;
  readonly basePath: TagFilterBasePath;
  /** Prefixed onto every test id so the two trees stay distinguishable. */
  readonly testIdPrefix: string;
  readonly ariaLabel: string;
  readonly wrapItem?: (tag: T, children: ReactNode) => ReactNode;
}

/**
 * Recursive component that renders a tag tree node with expand/collapse.
 */
function TagTreeItem<T>({
  node,
  depth,
  options,
  expandedTags,
  toggleTag,
  isActiveLink: checkActiveLink,
  onNavigate,
}: {
  readonly node: TagTreeNode<T>;
  readonly depth: number;
  readonly options: TagTreeOptions<T>;
  readonly expandedTags: Record<string, boolean>;
  readonly toggleTag: (tagId: string) => void;
  readonly isActiveLink: (href: Route) => boolean;
  readonly onNavigate?: () => void;
}) {
  const { view, basePath, testIdPrefix, wrapItem } = options;
  const { id: tagId, name: tagName } = view(node.tag);
  const hasChildren = node.children.length > 0;
  const isExpanded = expandedTags[tagId] ?? false;
  const href = `${basePath}?tag=${tagId}` as Route;
  const isActive = checkActiveLink(href);
  const indentSizeRem = 0.75; // matches Tailwind ml-3 visually for nesting

  const row = (
    <div className='flex items-center'>
      {/* Expand/collapse toggle for branches */}
      {hasChildren ? (
        <Button
          variant='ghost'
          size='sm'
          className='h-6 w-6 shrink-0 p-0 max-md:size-11'
          onClick={e => {
            e.stopPropagation();
            toggleTag(tagId);
          }}
          aria-expanded={isExpanded}
          aria-label={`${isExpanded ? 'Collapse' : 'Expand'} ${tagName}`}
          data-testid={`${testIdPrefix}tag-toggle-${tagId}`}
        >
          {isExpanded ? (
            <ChevronDown className='h-3 w-3' aria-hidden='true' />
          ) : (
            <ChevronRight className='h-3 w-3' aria-hidden='true' />
          )}
        </Button>
      ) : (
        <span
          className='inline-block w-6 shrink-0 max-md:w-11'
          aria-hidden='true'
        />
      )}

      {/* Tag link */}
      <Button
        variant='ghost'
        size='sm'
        className={cn(
          'h-auto min-w-0 flex-1 justify-start px-1 py-1.5 font-normal max-md:min-h-11',
          'hover:bg-accent hover:text-accent-foreground',
          'focus-visible:ring-ring focus-visible:ring-2 focus-visible:ring-offset-2',
          isActive && 'bg-accent text-accent-foreground font-medium'
        )}
        asChild
      >
        <Link
          href={href}
          onClick={onNavigate}
          aria-current={isActive ? 'page' : undefined}
          data-testid={`nav-link-${testIdPrefix}tag-${tagId}`}
        >
          <Tag className='mr-1.5 h-3 w-3 shrink-0' aria-hidden='true' />
          <span className='truncate'>{tagName}</span>
        </Link>
      </Button>
    </div>
  );

  return (
    <li
      className='list-none'
      style={{ marginLeft: `${depth * indentSizeRem}rem` }}
      data-testid={`${testIdPrefix}tag-tree-item-${tagId}`}
    >
      {wrapItem ? wrapItem(node.tag, row) : row}

      {/* Children (recursive) */}
      {hasChildren && isExpanded && (
        <ul aria-label={`${tagName} child tags`}>
          {node.children.map(child => (
            <TagTreeItem
              key={view(child.tag).id}
              node={child}
              depth={depth + 1}
              options={options}
              expandedTags={expandedTags}
              toggleTag={toggleTag}
              isActiveLink={checkActiveLink}
              onNavigate={onNavigate}
            />
          ))}
        </ul>
      )}
    </li>
  );
}

/**
 * Renders a complete tag tree.
 */
export function TagTree<T>({
  tree,
  options,
  isActiveLink: checkActiveLink,
  onNavigate,
}: {
  readonly tree: TagTreeNode<T>[];
  readonly options: TagTreeOptions<T>;
  readonly isActiveLink: (href: Route) => boolean;
  readonly onNavigate?: () => void;
}) {
  const [expandedTags, setExpandedTags] = useState<Record<string, boolean>>({});

  const toggleTag = useCallback((tagId: string) => {
    setExpandedTags(prev => ({
      ...prev,
      [tagId]: !prev[tagId],
    }));
  }, []);

  if (tree.length === 0) {
    return null;
  }

  return (
    <div data-testid={`${options.testIdPrefix}tag-tree-container`}>
      <ul className='m-0 space-y-0.5 p-0' aria-label={options.ariaLabel}>
        {tree.map(node => (
          <TagTreeItem
            key={options.view(node.tag).id}
            node={node}
            depth={0}
            options={options}
            expandedTags={expandedTags}
            toggleTag={toggleTag}
            isActiveLink={checkActiveLink}
            onNavigate={onNavigate}
          />
        ))}
      </ul>
    </div>
  );
}
