// The library a page at a time for a list that grows as it is scrolled (the Library page, the canvas's drawer): the
// pages so far as one list. The grid that shows it (VirtualGrid) asks for the next page when its end comes near.
// The pages are kept 30 minutes after the list is left, so Back to it finds them (and the place in them) at once.

import { useInfiniteQuery, type QueryKey } from '@tanstack/react-query';
import { itemsPage, type ItemsFilter } from '@scene/shared/api/items';
import type { Item } from '../../../common/media/item';

export const LIBRARY_PAGE = 60;
const KEPT_MS = 30 * 60_000;

export function useLibraryPages(key: QueryKey, filter: Omit<ItemsFilter, 'limit'>, enabled = true) {
  const query = useInfiniteQuery({
    queryKey: key,
    queryFn: ({ pageParam }) => itemsPage<Item>({ ...filter, limit: LIBRARY_PAGE }, pageParam),
    initialPageParam: '',
    getNextPageParam: (page) => page.next_cursor || undefined,
    enabled,
    gcTime: KEPT_MS,
  });
  return { ...query, items: query.data?.pages.flatMap((page) => page.items) };
}
