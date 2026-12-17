'use client';

import { useEffect, useState } from 'react';
import { Loader2, Palette as PaletteIcon, Plus, Save, Trash2 } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { useDescribeError } from '@/lib/errors';
import { useDeletePalette, usePalette, usePalettePresets, useSavePalette } from '@/lib/hooks/use-palette';
import { useClothingColors } from '@/lib/hooks/use-translated-constants';
import {
  MAX_SWATCHES,
  MAX_SWATCH_NAME,
  SWATCH_ROLES,
  parseHex,
  type Palette,
  type PaletteInput,
  type PalettePreset,
  type SwatchInput,
  type SwatchRole,
} from '@/lib/palette';

// A new swatch has no server id yet, so the editor gives every swatch a key of its own.
type DraftSwatch = SwatchInput & { key: string };
type Draft = Omit<PaletteInput, 'swatches'> & { swatches: DraftSwatch[] };

let nextKey = 0;
const draftSwatch = (swatch: SwatchInput): DraftSwatch => ({ ...swatch, key: `d${nextKey++}` });

const EMPTY_DRAFT: Draft = { source: 'custom', strictness: 'gentle', swatches: [] };

function toDraft({ version: _v, rev: _r, rescoring: _q, ...palette }: Palette): Draft {
  return { ...palette, swatches: palette.swatches.map(draftSwatch) };
}

function toInput(draft: Draft): PaletteInput {
  return { ...draft, swatches: draft.swatches.map(({ key: _key, ...swatch }) => swatch) };
}

function PresetGrid({ onPick }: { onPick: (preset: PalettePreset) => void }) {
  const t = useTranslations('palette');
  const { data: presets, isLoading } = usePalettePresets(true);

  if (isLoading) return <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />;

  return (
    <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
      {presets?.map((preset) => (
        <button
          key={preset.key}
          type="button"
          onClick={() => onPick(preset)}
          className="rounded-lg border p-2 text-left text-sm transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <span className="mb-1.5 block font-medium">{t(`presets.${preset.key}`)}</span>
          <span className="flex h-5 overflow-hidden rounded" aria-hidden>
            {preset.swatches.map((swatch, i) => (
              <span key={i} className="flex-1" style={{ backgroundColor: swatch.hex }} />
            ))}
          </span>
        </button>
      ))}
    </div>
  );
}

function RoleSelect({
  id,
  value,
  onChange,
}: {
  id: string;
  value: SwatchRole;
  onChange: (role: SwatchRole) => void;
}) {
  const t = useTranslations('palette');
  return (
    <Select value={value} onValueChange={(role) => onChange(role as SwatchRole)}>
      <SelectTrigger id={id} className="w-full sm:w-44">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {SWATCH_ROLES.map((role) => (
          <SelectItem key={role} value={role}>
            {t(`roles.${role}`)}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

function HexField({ id, value, onChange }: { id: string; value: string; onChange: (hex: string) => void }) {
  const t = useTranslations('palette');
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const valid = parseHex(text) !== null;

  return (
    <div className="flex items-center gap-2">
      <input
        type="color"
        value={value}
        onChange={(e) => onChange(e.target.value.toUpperCase())}
        aria-label={t('editor.pickColor')}
        className="h-10 w-12 shrink-0 cursor-pointer rounded border bg-transparent p-1"
      />
      <Input
        id={id}
        value={text}
        aria-invalid={!valid}
        onChange={(e) => {
          setText(e.target.value);
          const hex = parseHex(e.target.value);
          if (hex) onChange(hex);
        }}
        className="w-28 font-mono"
      />
    </div>
  );
}

function SwatchEditor({
  swatch,
  onChange,
  onRemove,
}: {
  swatch: DraftSwatch;
  onChange: (change: Partial<SwatchInput>) => void;
  onRemove: () => void;
}) {
  const t = useTranslations('palette');
  const tc = useTranslations('common');

  return (
    <div className="flex flex-wrap items-end gap-3 rounded-lg border bg-muted/30 p-3">
      <div className="space-y-1">
        <Label htmlFor="swatch-hex">{t('editor.color')}</Label>
        <HexField id="swatch-hex" value={swatch.hex} onChange={(hex) => onChange({ hex })} />
      </div>
      <div className="space-y-1">
        <Label htmlFor="swatch-name">{t('editor.name')}</Label>
        <Input
          id="swatch-name"
          value={swatch.name ?? ''}
          maxLength={MAX_SWATCH_NAME}
          onChange={(e) => onChange({ name: e.target.value })}
          className="w-44"
        />
      </div>
      <div className="space-y-1">
        <Label htmlFor="swatch-role">{t('editor.role')}</Label>
        <RoleSelect id="swatch-role" value={swatch.role} onChange={(role) => onChange({ role })} />
      </div>
      <Button type="button" variant="outline" onClick={onRemove}>
        <Trash2 className="mr-2 h-4 w-4" />
        {tc('remove')}
      </Button>
    </div>
  );
}

function AddSwatch({ full, onAdd }: { full: boolean; onAdd: (swatch: SwatchInput) => void }) {
  const t = useTranslations('palette');
  const colors = useClothingColors();
  const [hex, setHex] = useState('#7A8B6F');
  const [role, setRole] = useState<SwatchRole>('core');

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-end gap-3">
        <div className="space-y-1">
          <Label htmlFor="new-swatch-hex">{t('editor.newColor')}</Label>
          <HexField id="new-swatch-hex" value={hex} onChange={setHex} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="new-swatch-role">{t('editor.addAs')}</Label>
          <RoleSelect id="new-swatch-role" value={role} onChange={setRole} />
        </div>
        <Button type="button" variant="outline" disabled={full} onClick={() => onAdd({ hex, role })}>
          <Plus className="mr-2 h-4 w-4" />
          {t('editor.addColor')}
        </Button>
        {/* Holds no value of its own, so the same shade can be picked again after it is removed. */}
        <Select
          value=""
          disabled={full}
          onValueChange={(value) => {
            const color = colors.find((c) => c.value === value);
            if (color) onAdd({ hex: color.hex, name: color.name, role });
          }}
        >
          <SelectTrigger className="w-full sm:w-48" aria-label={t('editor.addShade')}>
            <SelectValue placeholder={t('editor.addShade')} />
          </SelectTrigger>
          <SelectContent>
            {colors.map((color) => (
              <SelectItem key={color.value} value={color.value}>
                <span className="flex items-center gap-2">
                  <span
                    className="h-4 w-4 rounded-full border"
                    style={{ backgroundColor: color.hex }}
                    aria-hidden
                  />
                  {color.name}
                </span>
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      {full && <p className="text-sm text-muted-foreground">{t('editor.full', { max: MAX_SWATCHES })}</p>}
    </div>
  );
}

function SwatchGroups({
  swatches,
  selectedKey,
  onSelect,
}: {
  swatches: DraftSwatch[];
  selectedKey: string | null;
  onSelect: (key: string) => void;
}) {
  const t = useTranslations('palette');

  return SWATCH_ROLES.map((role) => {
    const group = swatches.filter((s) => s.role === role);
    if (group.length === 0) return null;
    return (
      <div key={role} role="group" aria-label={t(`roles.${role}`)} className="space-y-1.5">
        <div className="text-sm">
          <span className="font-medium">{t(`roles.${role}`)}</span>{' '}
          <span className="text-muted-foreground">{t(`roleHints.${role}`)}</span>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {group.map((swatch) => (
            <button
              key={swatch.key}
              type="button"
              onClick={() => onSelect(swatch.key)}
              aria-pressed={swatch.key === selectedKey}
              aria-label={t('editor.editSwatch', { swatch: swatch.name || swatch.hex })}
              title={swatch.name || swatch.hex}
              style={{ backgroundColor: swatch.hex }}
              className={`h-9 w-9 rounded-md border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                swatch.key === selectedKey ? 'ring-2 ring-primary ring-offset-2 ring-offset-background' : ''
              }`}
            />
          ))}
        </div>
      </div>
    );
  });
}

export function PaletteCard({ onDirtyChange }: { onDirtyChange?: (dirty: boolean) => void }) {
  const t = useTranslations('palette');
  const tc = useTranslations('common');
  const describeError = useDescribeError();
  const { data: palette, isLoading, isError } = usePalette();
  const save = useSavePalette();
  const remove = useDeletePalette();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [dirty, setDirty] = useState(false);
  const [showPresets, setShowPresets] = useState(false);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);

  // Keyed on the revision, so that a background refetch of the same palette keeps unsaved edits.
  const rev = palette?.rev;
  useEffect(() => {
    setDraft(palette ? toDraft(palette) : null);
    setDirty(false);
    setSelectedKey(null);
  }, [rev]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);

  const edit = (change: Partial<Draft>) => {
    setDraft((prev) => ({ ...(prev ?? EMPTY_DRAFT), ...change }));
    setDirty(true);
  };

  const pickPreset = (preset: PalettePreset) => {
    edit({
      source: 'preset',
      preset_key: preset.key,
      name: t(`presets.${preset.key}`),
      swatches: preset.swatches.map(draftSwatch),
    });
    setShowPresets(false);
    setSelectedKey(null);
  };

  const addSwatch = (swatch: SwatchInput) => {
    const existing = draft?.swatches.find((s) => s.hex === swatch.hex.toUpperCase());
    if (existing) {
      setSelectedKey(existing.key);
      return;
    }
    const added = draftSwatch({ ...swatch, hex: swatch.hex.toUpperCase() });
    edit({ swatches: [...(draft?.swatches ?? []), added] });
    setSelectedKey(added.key);
  };

  const handleSave = async () => {
    if (!draft) return;
    try {
      const saved = await save.mutateAsync(toInput(draft));
      toast.success(saved.rescoring ? t('savedRescoring') : t('saved'));
    } catch (error) {
      toast.error(describeError(error, t('saveFailed')));
    }
  };

  const handleRemove = async () => {
    if (!palette) {
      setDraft(null);
      setDirty(false);
      return;
    }
    if (!confirm(t('confirmRemove'))) return;
    try {
      await remove.mutateAsync();
      toast.success(t('removed'));
    } catch (error) {
      toast.error(describeError(error, t('removeFailed')));
    }
  };

  const selected = draft?.swatches.find((s) => s.key === selectedKey);

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <PaletteIcon className="h-5 w-5" />
          {t('title')}
        </CardTitle>
        <CardDescription>{t('description')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        {isLoading ? (
          <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
        ) : isError ? (
          // Offering an empty editor here would invite overwriting a palette that failed to load.
          <p className="text-sm text-destructive">{t('loadFailed')}</p>
        ) : !draft ? (
          <div className="space-y-4">
            <div className="space-y-2">
              <Button type="button" onClick={() => edit({})}>
                <Plus className="mr-2 h-4 w-4" />
                {t('startEmpty')}
              </Button>
              <p className="text-sm text-muted-foreground">{t('startEmptyHint')}</p>
            </div>
            <div className="space-y-2">
              <p className="text-sm font-medium">{t('startPreset')}</p>
              <p className="text-sm text-muted-foreground">{t('presetNote')}</p>
              <PresetGrid onPick={pickPreset} />
            </div>
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-end gap-3">
              <div className="min-w-[12rem] flex-1 space-y-1">
                <Label htmlFor="palette-name">{t('editor.paletteName')}</Label>
                <Input
                  id="palette-name"
                  value={draft.name ?? ''}
                  maxLength={MAX_SWATCH_NAME}
                  onChange={(e) => edit({ name: e.target.value })}
                />
              </div>
              <Button
                type="button"
                variant="outline"
                aria-expanded={showPresets}
                onClick={() => setShowPresets((v) => !v)}
              >
                {t('replaceWithPreset')}
              </Button>
            </div>
            {showPresets && (
              <div className="space-y-2">
                <p className="text-sm text-muted-foreground">{t('presetNote')}</p>
                <PresetGrid onPick={pickPreset} />
              </div>
            )}

            {draft.swatches.length === 0 && (
              <p className="text-sm text-muted-foreground">{t('editor.empty')}</p>
            )}
            <SwatchGroups
              swatches={draft.swatches}
              selectedKey={selectedKey}
              onSelect={(key) => setSelectedKey(key === selectedKey ? null : key)}
            />
            {selected && (
              <SwatchEditor
                key={selected.key}
                swatch={selected}
                onChange={(change) =>
                  edit({
                    swatches: draft.swatches.map((s) => (s.key === selected.key ? { ...s, ...change } : s)),
                  })
                }
                onRemove={() => {
                  edit({ swatches: draft.swatches.filter((s) => s.key !== selected.key) });
                  setSelectedKey(null);
                }}
              />
            )}
            <AddSwatch full={draft.swatches.length >= MAX_SWATCHES} onAdd={addSwatch} />

            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                onClick={handleSave}
                disabled={!dirty || draft.swatches.length === 0 || save.isPending}
              >
                {save.isPending ? (
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                ) : (
                  <Save className="mr-2 h-4 w-4" />
                )}
                {t('save')}
              </Button>
              <Button type="button" variant="outline" onClick={handleRemove} disabled={remove.isPending}>
                {palette ? t('remove') : tc('cancel')}
              </Button>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}
