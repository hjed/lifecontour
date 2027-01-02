import { useQuery } from '@tanstack/react-query';
import { getGearItems } from '@/lib/api/gearItems';

export function useGearItems() {
  const {
    data: gearItems,
    isError,
    refetch,
  } = useQuery({
    queryKey: ['gear-items'],
    queryFn: () => getGearItems(),
  });
  const gearName = (gearItemId: string) =>
    gearItems?.find(gear => gear.id === gearItemId)?.name ??
    'Unknown gear item';
  return { gearItems, gearName, isError, refetch };
}
