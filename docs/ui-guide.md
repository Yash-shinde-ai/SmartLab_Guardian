# SmartLab Guardian UI guide

Use this to build another website in the same style. It has four parts:
1. the original prompts
2. a ready-to-paste prompt for another agent
3. the design system
4. every component and page

## 1. The original prompts (as given)

**UI theme prompt** (sent with an HR-dashboard reference screenshot):

> critical task look over!!!!!! complete this also when you finish perviously all and then design the ui according
> to the build and below are instructions: i have uploded the ui ref you have to build exact same ui theme ..for whole
> app and all pages accordingly how needed also you can use the heavy work frames like react and dont make ai slop ui
> show you creativity : you should add the best ,unique ,professional and classic,attractive ,beatutiful hovers
> effects,transitions,images,background,motions,components,liquid glass effects,glassseffects,containers,smooth ness,
> also add the ai assistant for the app guaidance and can contraol and take assces for ll over app as per user for
> taking the ui components and all the thinks u can use the web and tools

**Dashboard redesign prompt** (sent with a basketball-player stats dashboard screenshot):

> make the dash board look this but this is for the player you make it for the our project you can add the diff img
> instead of the player image

The two reference screenshots are not stored in the project. Attach them again when you brief the other agent.

## 2. Ready-to-paste prompt for another agent

```text
Build the UI for <PROJECT> in React 19 + Vite + TypeScript, using react-router 7, lucide-react icons and plain CSS
(one theme.css with CSS variables; no UI kit). Follow the attached reference screenshots exactly for layout and feel.

App shell (all pages except the dashboard home):
- Left sidebar, 280px, deep navy (#070f24 to #16244b), collapsible groups with small uppercase section labels,
  an "AI Copilot" item at the top, count badges on items, a user block at the bottom.
- Top bar: frosted glass (backdrop-filter blur) with breadcrumbs, a search box showing a Ctrl+K hint, a live-status
  pill, a notification bell with a count, and a profile menu.
- Workspace: light (#f4f6fb), white cards with 12-16px radius and soft layered shadows, Inter font at 14px.
- Primary colour indigo #3c3ff0, with tinted tones for status: blue, violet, amber, red, green, cyan, each with a
  pale 50-shade background.

Page pattern: a page head (title, subtitle, actions), then a row of KPI cards (tinted icon tile, big number, hint),
then a filter bar (search, select chips), then a data table with status pills, checkbox selection with a bulk-action
bar, and numbered pagination with a rows-per-page selector.

Dashboard home is a "stage": one large rounded card (30px radius) with a layered radial gradient
(pink #f472b6, purple #a855f7, blue #3b82f6, over a #5b21b6 to #3b5bdb linear base).
- Top: a pill navigation and a selector.
- Left: a hero SVG illustration that fits the product, floating gently.
- Centre: a radar/star chart (6 axes, dashed rings, glowing red outline, a huge faint number in the middle, values on
  each axis, outline draws in on load).
- Right: a title, three glass stat tiles (one solid red accent, one glass, one white) and two smaller tiles.
- Bottom: a glass table (white at 13% opacity, 1px white border at 22%) and a live feed card with tabs.

Motion: cards rise and fade in with a stagger, tiles lift 3px on hover, buttons get a soft glow, skeleton shimmer
while loading, a pulsing live dot. One easing everywhere: cubic-bezier(0.22, 1, 0.36, 1). Respect
prefers-reduced-motion by turning all of it off.

Extras:
- Ctrl+K command palette (pages, records, quick actions).
- Ctrl+J AI assistant panel (liquid-glass panel with typing dots and suggested-action buttons; actions run only after
  the user clicks).
- Login page split in two: an illustrated side with feature bullets and a form card.

No placeholder or demo data. Every number comes from the API, and empty states explain what to do.
```

## 3. Design system (`dashboard/src/theme.css`, about 620 lines)

**Libraries:**
- React 19, react-router-dom 7, lucide-react (icons), recharts (charts), Vite 8, vitest.
- No component kit: everything is custom CSS with the `sg-` prefix.

**Font:** Inter, then Segoe UI and system-ui; 14px base; `cv11` and `ss01` features.

**Colours:**

| Token | Value | Use |
| --- | --- | --- |
| `--navy-950` to `--navy-800` | #070f24, #0b1530, #0f1b3d, #16244b | Sidebar |
| `--bg` / `--surface` | #f4f6fb / #ffffff | Workspace and cards |
| `--line` / `--line-strong` | #e6e9f2 / #d7dcea | Borders |
| `--text` / `--muted` | #0f172a / #64748b | Text |
| `--primary` | #3c3ff0 (50: #eef0ff, ring rgba(60,63,240,.28)) | Buttons, focus, active nav |
| Status tones | blue #3b82f6, violet #7c5cff, amber #f59e0b, red #ef4444, green #16a34a, cyan #0891b2 | Pills, KPI icon tiles |

**Shape and depth:**
- Radius 8, 12 or 16px; 30px on the stage.
- Shadows xs, sm, md and lg, layered with a low-opacity navy.
- 11 glass surfaces use `backdrop-filter`: top bar, Copilot, palette, stage tiles and table.

**Motion:**
- Easing: `--ease: cubic-bezier(0.22, 1, 0.36, 1)`.
- Keyframes:
  - General: `sg-rise`, `sg-fade`, `sg-drop`, `sg-slide`, `sg-pop`, `sg-pulse`, `sg-shimmer`, `sg-spin`, `sg-bounce`, `sg-float`.
  - Classroom: `sg-hand-glow` (raised-hand seat), `sg-wave`.
  - Stage: `sg-stage-in`, `sg-sheen`, `sg-blink`, `sg-breathe`, `sg-draw` (radar outline).
- All motion is switched off under `prefers-reduced-motion`.

## 4. Components

**Shell and navigation** (`layouts/DashboardLayout.tsx`):
- Sidebar with brand mark, collapsible groups (MONITORING, CLASSROOM, SECURITY, CONTROL, INSIGHTS, ADMINISTRATION) and role-filtered items.
- Count badges (alerts, raised hands) and a collapse button.
- Glass top bar with breadcrumbs, search with a `Ctrl K` key hint, live pill, notification bell and count, and a profile menu with logout.
- Alert strip across the top for new HIGH alerts.

**Reusable building blocks** (`components/LiveUi.tsx`):
- `Page`: page head with section label, title, subtitle and action buttons.
- `Panel`: white card with header, subtitle and actions.
- `StatCard` / `Stats`: KPI card with a tinted icon tile, value and hint (tones: blue, violet, amber, red, green, cyan).
- `Pill`, `StatusPill`: status badges (online, offline, warning, exam, raised hand, and so on).
- `Meter`: CPU, memory and disk bar with colour thresholds.
- `DataTable`: table with sticky header, row hover and empty state.
- `Paginator`: numbered pages plus a rows-per-page select.
- `Notice` (skeleton loader), `OverviewNotice` (connection state).
- Hooks: `useResource` (load and refresh), `useAction` (buttons with busy and error states).
- Formatters: `timestamp`, `relative` ("3 min ago"), `percent`.

**Special components:**
- `components/CommandPalette.tsx`: Ctrl+K overlay with grouped results and keyboard navigation.
- `components/Copilot.tsx`: Ctrl+J liquid-glass assistant with a floating button, typing dots and action buttons.
- `components/LabHero.tsx`: original SVG artwork for the stage (monitor with a shield, charts, a coral tower, keyboard, floating "Guarded N online" badge).
- `pages/DashboardStage.tsx`: gradient stage, pill nav, lab selector, `Radar` (6-axis star chart), glass tiles, "Workstation Stats" glass table, live feed with Alerts, Help and Offline tabs.
- Lab seat map (`sg-pc-grid`, `sg-pc`): one tile per PC; glows when a hand is raised.
- Help queue cards with seat badge, waiting timer and action buttons.
- Login page: split layout with illustration, feature list, form card and show/hide password.

**Form pieces:** `sg-field`, `sg-fieldset`, `sg-input-wrap`, `sg-check`, `sg-chip` / `sg-chips`, `sg-btn` (primary, ghost and danger variants), `sg-icon-btn`, `sg-kbd`.

**Pitfall:** `.sg-route button:not([class])` styles bare buttons white. Always give a button a class.

## 5. Pages (for screenshots)

All pages are at `http://127.0.0.1:8010/<path>` once the backend is running.

| Group | Pages (path) |
| --- | --- |
| Monitoring | Dashboard `/dashboard`, Lab Intelligence `/intelligence`, Lab View `/lab-view`, Labs `/labs`, Computers `/computers`, Student Activity `/activity` |
| Classroom | Command Center `/command-center`, Help Queue `/help-queue`, Attendance `/attendance`, Webcam Vision `/vision`, Enroll Workstations `/enrollment` |
| Security | Security Events `/alerts`, Notifications `/notifications` |
| Control | Schedules `/schedules`, Policies `/policies`, Shutdown `/shutdown`, Overrides `/overrides` |
| Insights | Reports `/reports`, Energy Analytics `/energy-analytics` |
| Administration | System Health `/system-health`, Users `/users`, Audit Logs `/audit-logs`, Settings `/settings` |
| Other | Login `/login`, Ctrl+K palette, Ctrl+J Copilot |
