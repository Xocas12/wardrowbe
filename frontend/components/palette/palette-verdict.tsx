'use client';

import { Ban, CheckCircle2, CircleDashed, CircleDot, type LucideIcon } from 'lucide-react';
import { useFormatter, useTranslations } from 'next-intl';
import { usePalette } from '@/lib/hooks/use-palette';
import { isTentative, type ItemPalette, type PaletteVerdict, type Swatch } from '@/lib/palette';
import { cn } from '@/lib/utils';

const VERDICT_STYLE: Record<PaletteVerdict, { icon: LucideIcon; className: string }> = {
  in: { icon: CheckCircle2, className: 'text-emerald-700 dark:text-emerald-400' },
  near: { icon: CircleDot, className: 'text-amber-700 dark:text-amber-400' },
  off: { icon: CircleDashed, className: 'text-muted-foreground' },
  avoid: { icon: Ban, className: 'text-muted-foreground' },
};

// The verdict as an icon and a word, never as colour alone.
export function PaletteBadge({ match, className }: { match: ItemPalette; className?: string }) {
  const t = useTranslations('palette');
  const { icon: Icon, className: tone } = VERDICT_STYLE[match.verdict];

  return (
    <span className={cn('inline-flex items-center gap-1 text-xs', tone, className)}>
      <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden />
      {t(`${isTentative(match) ? 'badgeProbably' : 'badge'}.${match.verdict}`)}
    </span>
  );
}

function Chip({ hex, label }: { hex: string; label: string }) {
  return (
    <span className="flex items-center gap-1.5">
      <span className="h-6 w-6 shrink-0 rounded border" style={{ backgroundColor: hex }} aria-hidden />
      {label}
    </span>
  );
}

// How one colour compares with the swatch it was judged against, in words.
export function PaletteExplanation({ match, nearest }: { match: ItemPalette; nearest?: Swatch | null }) {
  const t = useTranslations('palette');
  const format = useFormatter();
  const differences = match.reasons.map((reason) => t(`reasons.${reason}`));

  return (
    <div className="space-y-1.5 text-sm">
      <PaletteBadge match={match} className="text-sm" />
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-muted-foreground">
        <Chip hex={match.hex} label={t('explanation.thisColor')} />
        {nearest && (
          <Chip
            hex={nearest.hex}
            label={t(nearest.role === 'avoid' ? 'explanation.avoided' : 'explanation.nearest', {
              swatch: nearest.name || nearest.hex,
            })}
          />
        )}
      </div>
      {nearest && differences.length > 0 && (
        <p className="text-muted-foreground">
          {t('explanation.differences', { differences: format.list(differences) })}
        </p>
      )}
      {match.range_notes.map((note) => (
        <p key={note} className="text-muted-foreground">
          {t(`rangeNotes.${note}`)}
        </p>
      ))}
    </div>
  );
}

export function ItemPaletteDetail({ match }: { match: ItemPalette }) {
  const { data: palette } = usePalette();
  const nearest = palette?.swatches.find((s) => s.id === match.nearest_swatch_id);
  return <PaletteExplanation match={match} nearest={nearest} />;
}
