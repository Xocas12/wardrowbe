'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { invalidatePaletteCaches } from '@/lib/hooks/cache-invalidation';
import { queryKeys } from '@/lib/hooks/query-keys';
import { applySessionToken, useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import type { Palette, PaletteInput, PalettePreset } from '@/lib/palette';

export function usePalette() {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.palette.current,
    queryFn: () => api.get<Palette | null>('/palette'),
    enabled: status !== 'loading',
  });
}

export function usePalettePresets(enabled: boolean) {
  const { status } = useSession();
  useSetTokenIfAvailable();

  return useQuery({
    queryKey: queryKeys.palette.presets,
    queryFn: () => api.get<PalettePreset[]>('/palette/presets'),
    enabled: enabled && status !== 'loading',
    staleTime: Infinity,
  });
}

export function useSavePalette() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: (data: PaletteInput) => {
      applySessionToken(session);
      return api.put<Palette>('/palette', data);
    },
    onSuccess: (palette) => {
      queryClient.setQueryData(queryKeys.palette.current, palette);
      invalidatePaletteCaches(queryClient);
    },
  });
}

export function useDeletePalette() {
  const queryClient = useQueryClient();
  const { data: session } = useSession();

  return useMutation({
    meta: { toastsOwnErrors: true },
    mutationFn: () => {
      applySessionToken(session);
      return api.delete('/palette');
    },
    onSuccess: () => {
      queryClient.setQueryData(queryKeys.palette.current, null);
      invalidatePaletteCaches(queryClient);
    },
  });
}
