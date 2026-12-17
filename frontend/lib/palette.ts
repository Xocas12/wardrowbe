import type { ItemFilter } from '@/lib/types';

// Mirrors backend/app/schemas/palette.py.
export const SWATCH_ROLES = ['core', 'neutral', 'accent', 'avoid'] as const;
export type SwatchRole = (typeof SWATCH_ROLES)[number];

export const STRICTNESS_VALUES = ['off', 'gentle', 'strict'] as const;
export type Strictness = (typeof STRICTNESS_VALUES)[number];

export const PALETTE_VERDICTS = ['in', 'near', 'off', 'avoid'] as const;
export type PaletteVerdict = (typeof PALETTE_VERDICTS)[number];

export const PALETTE_REASONS = [
  'lighter', 'darker', 'more_saturated', 'more_muted', 'warmer', 'cooler',
] as const;

export const PALETTE_RANGE_NOTES = [
  'darker_than_palette', 'lighter_than_palette', 'more_muted_than_palette', 'brighter_than_palette',
] as const;

export const PRESET_KEYS = [
  'light-spring', 'true-spring', 'bright-spring',
  'light-summer', 'true-summer', 'soft-summer',
  'soft-autumn', 'true-autumn', 'dark-autumn',
  'dark-winter', 'true-winter', 'bright-winter',
] as const;

export const MAX_SWATCHES = 80;
export const MAX_SWATCH_NAME = 50;

export interface Swatch {
  id: string;
  hex: string;
  name?: string | null;
  role: SwatchRole;
}

export interface Palette {
  version: number;
  rev: number;
  name?: string | null;
  source: 'preset' | 'custom' | 'imported';
  preset_key?: string | null;
  strictness: Strictness;
  contrast?: 'low' | 'medium' | 'high' | null;
  swatches: Swatch[];
  rescoring?: boolean;
}

export type SwatchInput = Omit<Swatch, 'id'> & { id?: string };
export type PaletteInput = Omit<Palette, 'version' | 'rev' | 'rescoring' | 'swatches'> & {
  swatches: SwatchInput[];
};

export interface PalettePreset {
  key: string;
  swatches: { hex: string; role: SwatchRole }[];
}

export interface ItemPalette {
  fit: number;
  verdict: PaletteVerdict;
  confidence: 'high' | 'medium' | 'low';
  borderline: boolean;
  hex: string;
  nearest_swatch_id: string;
  reasons: string[];
  range_notes: string[];
}

// A verdict read from a coarse shade name, or one that a small error would flip, is worded as
// "probably".
export function isTentative(match: Pick<ItemPalette, 'confidence' | 'borderline'>): boolean {
  return match.confidence === 'low' || match.borderline;
}

export const HEX_COLOR = /^#[0-9a-f]{6}$/i;

// Accepts what people paste: with or without the hash, or the three-digit short form.
export function parseHex(text: string): string | null {
  const digits = text.trim().replace(/^#/, '');
  const full = /^[0-9a-f]{3}$/i.test(digits) ? digits.replace(/./g, '$&$&') : digits;
  return HEX_COLOR.test(`#${full}`) ? `#${full.toUpperCase()}` : null;
}

// The wardrobe's palette filter. "outside" covers colours to avoid as well, and the near-face
// variant is the list people act on when clearing out.
export const PALETTE_FILTERS: Record<string, Pick<ItemFilter, 'palette_verdict' | 'near_face'>> = {
  in: { palette_verdict: ['in'] },
  near: { palette_verdict: ['near'] },
  outside: { palette_verdict: ['off', 'avoid'] },
  outsideNearFace: { palette_verdict: ['off', 'avoid'], near_face: true },
};
