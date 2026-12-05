'use client';

import { useMemo } from 'react';
import { buildTagTree, type TagTreeAdapter } from '@/lib/tags/buildTagTree';
import type { TagTreeState } from './TagTreeSheet';

/** The parts of a namespace's tag listing query the sheet reads. */
export interface TagListQuery<T> {
  readonly data: { readonly data: T[] } | undefined;
  readonly isError: boolean;
  readonly refetch: () => unknown;
}

/** Turns a namespace's tag listing into the state a `TagTreeSheet` shows. */
export function useTagTreeState<T>(
  { data, isError, refetch }: TagListQuery<T>,
  view: TagTreeAdapter<T>
): TagTreeState<T> {
  return useMemo<TagTreeState<T>>(() => {
    if (data) {
      return { status: 'ready', tree: buildTagTree(data.data, view) };
    }
    if (isError) {
      return { status: 'error', retry: () => void refetch() };
    }
    return { status: 'loading' };
  }, [data, isError, refetch, view]);
}
