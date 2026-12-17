import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import WardrobePage from '@/app/dashboard/wardrobe/page'
import { PaletteCard } from '@/components/palette/palette-card'
import { PaletteBadge, PaletteExplanation } from '@/components/palette/palette-verdict'
import { api } from '@/lib/api'
import { parseHex, type ItemPalette, type Palette } from '@/lib/palette'

const nav = vi.hoisted(() => ({ params: new URLSearchParams() }))

vi.unmock('next-intl')
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), prefetch: vi.fn(), back: vi.fn() }),
  usePathname: () => '/dashboard/wardrobe',
  useSearchParams: () => nav.params,
}))
vi.mock('@/lib/api', () => ({
  api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
  setAccessToken: vi.fn(),
}))

function messages(namespace: string) {
  return JSON.parse(
    readFileSync(resolve(__dirname, '..', 'messages', 'en', `${namespace}.json`), 'utf8'),
  )
}

function wrapper({ children }: { children: ReactNode }) {
  const all = Object.fromEntries(
    ['wardrobe', 'constants', 'common', 'palette', 'errors'].map((ns) => [ns, messages(ns)]),
  )
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  })
  client.setQueryData(['user-profile'], { timezone: 'UTC' })
  return (
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale="en" messages={all}>
        {children}
      </NextIntlClientProvider>
    </QueryClientProvider>
  )
}

const PALETTE: Palette = {
  version: 1,
  rev: 3,
  name: 'Mine',
  source: 'custom',
  strictness: 'gentle',
  swatches: [
    { id: 's1', hex: '#B25A38', name: 'Rust', role: 'core' },
    { id: 's2', hex: '#000000', name: 'Black', role: 'avoid' },
  ],
}

const MATCH: ItemPalette = {
  fit: 20,
  verdict: 'off',
  confidence: 'high',
  borderline: false,
  hex: '#1F3A93',
  nearest_swatch_id: 's1',
  reasons: ['darker', 'cooler'],
  range_notes: ['darker_than_palette'],
}

const PRESETS = [{ key: 'soft-autumn', swatches: [{ hex: '#A67B5B', role: 'core' }] }]

function mockApi({ palette = null, items = [] }: { palette?: Palette | null; items?: unknown[] } = {}) {
  vi.mocked(api.get).mockImplementation(async (path) => {
    if (path === '/palette') return palette
    if (path === '/palette/presets') return PRESETS
    if (path === '/items') return { items, total: items.length, page: 1, page_size: 20, has_more: false }
    if (path === '/items/types') return []
    return {}
  })
}

beforeEach(() => {
  vi.clearAllMocks()
  nav.params = new URLSearchParams()
})

describe('palette verdict', () => {
  it.each([
    ['in', 'In palette'],
    ['near', 'Near palette'],
    ['off', 'Outside palette'],
    ['avoid', 'On your avoid list'],
  ] as const)('says the verdict "%s" in words', (verdict, text) => {
    render(<PaletteBadge match={{ ...MATCH, verdict }} />, { wrapper })
    expect(screen.getByText(text)).toBeInTheDocument()
  })

  it.each([{ confidence: 'low' as const }, { borderline: true }])(
    'is worded as probable when uncertain: %o',
    (change) => {
      render(<PaletteBadge match={{ ...MATCH, ...change }} />, { wrapper })
      expect(screen.getByText('Probably outside palette')).toBeInTheDocument()
    },
  )

  it('explains the nearest colour and how the item differs from it', () => {
    render(<PaletteExplanation match={MATCH} nearest={PALETTE.swatches[0]} />, { wrapper })
    expect(screen.getByText('Nearest in your palette: Rust')).toBeInTheDocument()
    expect(screen.getByText('In comparison it is darker and cooler.')).toBeInTheDocument()
    expect(screen.getByText('Darker than most of your palette.')).toBeInTheDocument()
  })

  it('names an avoided colour as one', () => {
    render(
      <PaletteExplanation match={{ ...MATCH, verdict: 'avoid' }} nearest={PALETTE.swatches[1]} />,
      { wrapper },
    )
    expect(screen.getByText('Close to a color you avoid: Black')).toBeInTheDocument()
  })
})

describe('parseHex', () => {
  it.each([
    ['#b25a38', '#B25A38'],
    [' B25A38 ', '#B25A38'],
    ['#fa0', '#FFAA00'],
    ['#12345', null],
    ['rust', null],
  ])('reads %s as %s', (text, expected) => {
    expect(parseHex(text)).toBe(expected)
  })
})

describe('PaletteCard', () => {
  it('starts from a preset and saves it', async () => {
    mockApi()
    vi.mocked(api.put).mockResolvedValue({ ...PALETTE, rev: 1 })
    render(<PaletteCard />, { wrapper })

    fireEvent.click(await screen.findByText('Soft Autumn'))
    fireEvent.click(screen.getByRole('button', { name: 'Save palette' }))

    await waitFor(() => expect(api.put).toHaveBeenCalled())
    expect(vi.mocked(api.put).mock.calls[0]).toEqual([
      '/palette',
      {
        source: 'preset',
        preset_key: 'soft-autumn',
        name: 'Soft Autumn',
        strictness: 'gentle',
        swatches: [{ hex: '#A67B5B', role: 'core' }],
      },
    ])
  })

  it('keeps swatch ids when a palette is edited', async () => {
    mockApi({ palette: PALETTE })
    vi.mocked(api.put).mockResolvedValue({ ...PALETTE, rev: 4 })
    render(<PaletteCard />, { wrapper })

    expect(await screen.findByText('Save palette')).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Edit Rust' }))
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Brick' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save palette' }))

    await waitFor(() => expect(api.put).toHaveBeenCalled())
    const [, body] = vi.mocked(api.put).mock.calls[0] as [string, Palette]
    expect(body.swatches).toEqual([{ ...PALETTE.swatches[0], name: 'Brick' }, PALETTE.swatches[1]])
    expect(body).not.toHaveProperty('rev')
  })

  it('selects an existing colour instead of adding it twice', async () => {
    mockApi({ palette: PALETTE })
    render(<PaletteCard />, { wrapper })

    fireEvent.change(await screen.findByLabelText('New color'), { target: { value: 'b25a38' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add color' }))

    const core = screen.getByRole('group', { name: 'Best colors' })
    expect(within(core).getAllByRole('button')).toHaveLength(1)
    expect(within(core).getByRole('button')).toHaveAttribute('aria-pressed', 'true')
  })

  it('does not offer an empty editor when the palette fails to load', async () => {
    vi.mocked(api.get).mockRejectedValue(new Error('down'))
    render(<PaletteCard />, { wrapper })

    expect(await screen.findByText(/Couldn't load your palette/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Enter my own colors' })).not.toBeInTheDocument()
  })
})

describe('wardrobe palette filter', () => {
  const itemParams = () =>
    vi.mocked(api.get).mock.calls.filter(([path]) => path === '/items').at(-1)?.[1]?.params

  it('asks for items outside the palette that are worn near the face', async () => {
    nav.params = new URLSearchParams('palette=outsideNearFace')
    mockApi({ palette: PALETTE })
    render(<WardrobePage />, { wrapper })

    await waitFor(() =>
      expect(itemParams()).toMatchObject({ palette_verdict: 'off,avoid', near_face: 'true' }),
    )
  })

  it('ignores an unknown value in the address', async () => {
    nav.params = new URLSearchParams('palette=constructor')
    mockApi({ palette: PALETTE })
    render(<WardrobePage />, { wrapper })

    await waitFor(() => expect(itemParams()).toBeDefined())
    expect(itemParams()).not.toHaveProperty('palette_verdict')
  })

  it('offers no palette filter to someone without a palette', async () => {
    mockApi()
    render(<WardrobePage />, { wrapper })

    fireEvent.click(await screen.findByRole('button', { name: 'Filters' }))
    expect(screen.queryByRole('combobox', { name: 'Color palette' })).not.toBeInTheDocument()
  })
})
