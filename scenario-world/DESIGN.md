# Scenario World — Design System

## 1. Purpose
An internal Walker Hill operator console for running a persona-grounded Christmas package simulation and reading the result quickly. It is a working surface, not a marketing page.

## 2. Visual direction
Quiet hospitality: warm paper, deep forest, restrained brass. The interface should feel like a printed operations brief that happens to be interactive. Dense enough for repeated use, calm enough to read a long report.

## 3. Tokens
### Color
- `--bg`: `#f4efe6` — warm paper
- `--surface`: `#fffdf8` — card surface
- `--surface-2`: `#f8f2e8` — inset surface
- `--ink`: `#1d2520` — primary text
- `--muted`: `#6b7168` — secondary text
- `--forest`: `#173b30` — primary brand / button
- `--forest-2`: `#255545` — hover / accent
- `--gold`: `#b68b4c` — signal accent
- `--line`: `#ddd3c3` — borders
- `--danger`: `#9d3f34` — errors
- `--success`: `#2f6b4f` — completed state

### Typography
- Display: `Georgia, "Times New Roman", serif`
- UI/body: `-apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`
- Mono: `"SFMono-Regular", Consolas, monospace`
- Scale: 12 / 13 / 14 / 16 / 20 / 28 / 40 px
- Eyebrows: 11px, uppercase, 0.14em tracking, muted

### Spacing and shape
- Base unit: 4px
- Card radius: 18px; control radius: 10px; pill radius: 999px
- Page gutter: 24px desktop, 16px mobile
- Shadow: `0 18px 50px rgba(29, 37, 32, 0.08)`
- Border: 1px solid `--line`

## 4. Layout
- Desktop: 360px setup rail + fluid workspace, max width 1440px.
- Workspace: header, stat row, result/report split, graph summary.
- Tablet: setup rail stacks above workspace.
- Mobile: single column; no horizontal overflow; report and tables scroll inside their cards.

## 5. Components
- **Top bar**: wordmark, service status pill, mode pill.
- **Setup panel**: prompt textarea, package select, date/seed row, persona checkbox cards, ledger toggle, primary run button.
- **Stat cards**: compact numeric readouts with uppercase labels.
- **Result panel**: status chip, metadata grid, persona result table.
- **Report panel**: scrollable, readable markdown rendering.
- **Graph panel**: type-group bars and product reference list.

## 6. Motion
Only `transform`, `opacity`, and `filter`. 160–220ms ease. Respect `prefers-reduced-motion`.

## 7. Accessibility and content
- Every control has a visible label.
- Focus ring: 2px gold outline with 2px offset.
- Run status uses `aria-live="polite"`.
- Errors use `role="alert"`.
- Numbers are right-aligned in tables; Korean text is never clipped.
- Copy is direct and operational. No exclamation marks, no fake urgency, no invented metrics.
