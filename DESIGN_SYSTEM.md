# ScreenQR Quiet Glass — Cross-OS Minimalist Design System (v1.2.0)

> **Design Philosophy**: *Invisible until summoned. Calm monochrome surfaces, crisp typographic hierarchy, hairline `1px` elevation, single primary action, zero visual clutter.*

ScreenQR sits directly on top of whatever the user is reading, watching, or coding. Loud neon borders, boxy multi-colored pills, and blinding white titlebars break focus and feel cheap. **Quiet Glass** aligns every ScreenQR surface — Windows 11, macOS, Linux, Offline PWA, Android Material 3, and iOS HIG — to one unified token specification (`design/tokens.json`).

---

## 1. Core Design Principles

1. **Monochrome-First Craft**: 95% of every surface uses neutral obsidian (`#0C0D10` / `#13151A` / `#1A1D24`) in Dark mode or ceramic (`#F7F8FA` / `#FFFFFF`) in Light mode. The primary action button is crisp inverted monochrome (`#F3F4F6` fill with `#0C0D10` text in Dark mode; `#111318` fill with `#FFFFFF` text in Light mode) — never screaming neon green.
2. **Micro-Dose Semantic Color**:
   - `#34D399` (Emerald): reserved strictly for the thin `2px` laser corner ticks on screen and a subtle `6px` status dot ("Скопировано").
   - `#FBBF24` (Amber): caution shield banners only.
   - `#F87171` (Crimson): danger shield banners (`javascript:`, Punycode phishing, executable links) only.
3. **Zero Redundancy in Action HUD**:
   - Show the domain or key label **once** as the hero line (`14pt` semibold), followed by at most **one** quiet secondary line (truncated path / SSID / SBP sum). Never repeat the same domain in a title, full URL, AND a "Domain:" row simultaneously.
   - Replace nested bracket labels (`Копировать [C]`) with subtle muted keycap hints (`C`, `↵`, `R`, `H`, `Esc`).
4. **Native OS Chrome Everywhere**:
   - **Windows 11**: Every window (`ActionHUD`, `EmptyToast`, `SettingsHistoryWindow`, `TestQRWindow`) applies native DWM attributes: `DWMWA_USE_IMMERSIVE_DARK_MODE (20)`, `DWMWA_WINDOW_CORNER_PREFERENCE (33) = DWMWCP_ROUND`, `DWMWA_BORDER_COLOR (34) = #242832`, and `DWMWA_CAPTION_COLOR (35) = #0C0D10`. Zero white titlebars on dark windows.
   - **macOS**: Native dark vibrancy palette + `SF Pro Text` + `Cmd` keycap glyphs (`⌘`).
   - **Linux**: Clean borderless compositor-friendly geometry + `Inter`/`Ubuntu` typography.
   - **Android**: Material 3 dynamic/obsidian tokens, `1dp` hairline outlined cards, pill CTA in Bottom Sheet.
   - **iOS**: Apple HIG dark/light adaptive materials (`ultraThinMaterial`), SF Symbols, concise single-action cards.
   - **Offline PWA**: Responsive single-screen glass deck with automatic `prefers-color-scheme` + manual Dark/Light switch.
5. **DPI-Safe Zero-Clipping Guarantee**:
   - Every container sizes dynamically from measured content (`update_idletasks()` / flexbox wrap) with generous `16–20px` padding and explicit text wrapping so Russian and English labels never clip at `100%`, `125%`, `150%`, or `200%` display scaling.

---

## 2. Canonical Color Palette (`design/tokens.json`)

| Token | Dark (Default) | Light | Usage |
| :--- | :--- | :--- | :--- |
| `bg_canvas` | `#0C0D10` | `#F7F8FA` | App background, window caption bar |
| `bg_surface` | `#13151A` | `#FFFFFF` | Primary cards, Action HUD, modals |
| `bg_elevated` | `#1A1D24` | `#F1F3F6` | Secondary inputs, ghost chips, tabs |
| `bg_hover` | `#22262F` | `#E8EBF0` | Interactive hover fill |
| `border_subtle` | `#242832` | `#E4E7EC` | Hairline `1px` borders & dividers |
| `text_primary` | `#F3F4F6` | `#111318` | Hero titles, primary labels |
| `text_secondary` | `#9CA3AF` | `#4B5563` | URL paths, subtitles, field values |
| `text_muted` | `#6B7280` | `#7C8594` | Latency, timestamps, keyboard hints |
| `cta_bg` / `cta_text` | `#F3F4F6` / `#0C0D10` | `#111318` / `#FFFFFF` | Primary action button |
| `accent_success` | `#34D399` | `#059669` | `6px` copied dot, `2px` laser corner ticks |
| `accent_caution` | `#FBBF24` | `#D97706` | Caution security badge |
| `accent_danger` | `#F87171` | `#DC2626` | Danger security banner & block state |

---

## 3. Action HUD Anatomy (`368px` Compact Spotlight Card)

```
┌────────────────────────────────────────────────────────┐  ← 1px #242832 + DWM Rounded
│  Ссылка · 18 мс · ● Скопировано             [1][2]  ×  │  ← Quiet 9pt header
│                                                        │
│  rozetkaaaa.github.io                                  │  ← Hero 14pt semibold
│  /ScreenQR/                                            │  ← Single muted 9.5pt line
│                                                        │
│  ┌──────────────────────────────────────────────────┐  │
│  │               Открыть ссылку                  ↵  │  │  ← Crisp monochrome CTA
│  └──────────────────────────────────────────────────┘  │
│  Копировать C    Область R    История H          Esc   │  ← Quiet ghost footer
└────────────────────────────────────────────────────────┘
```

- **Max 3 visual zones** (quiet meta header, clean hero payload, crisp action bar).
- **Security Shield**: When `risk_level` is `caution` or `danger`, an inline softly-tinted banner appears cleanly between hero payload and CTA, and primary CTA shifts to safe copy/confirm framing.
- **Empty Toast**: Single compact `300px` pill (`QR не найден · Выделить область R`) auto-fading in `2.2s`.
