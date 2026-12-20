# Changelog

## 2026-12-19

### Changed

- See finer detail at maximum zoom on Original GOTY, Tamriel Rebuilt, Project Cyrodiil, Skyrim: Home of the Nords and Lyithdonea. All six maps now use 1024×1024 pixels per exterior cell. Shared links, saved progress, notes and markers keep their original coordinates and catalog bindings.

## 2026-12-18

### Added

- Explore Sea of Destiny as a sixth map with searchable locations, entrances and shareable views. The map uses the PMR 1.1c main file with SoD Complete.
- See finer details at maximum zoom in Sea of Destiny. Existing map links keep their original scale.

## 2026-09-16

### Added

- Add an optional Transport overlay to Original Morrowind, Tamriel Rebuilt, Skyrim: Home of the Nords and Project Cyrodiil, with independent Land transport, Water transport and Guild guides toggles.
- Show direct travel connections and boarding stops from each map's exact game/mod snapshot. Include boats, waterstriders, gondolas, silt striders, carriages, caravans and palanquins; preserve travel direction and annotate known quest, rank and faction requirements.
- Add transport stop cards with departure destinations, carrier names, linked UESP titles and a copy-link action. Selecting a destination centers the map on its stop; shared links restore the selected stop and transport networks.

### Changed

- Use thin, bright transport lines without dark outlines, with distinct line patterns and stop shapes. Highlight departures from the selected stop and keep the transport overlay independent of place and progress filters.
- Remember transport network choices per map and support browser Back/Forward navigation. Load transport catalogs only when enabled, with a separate retry if transport data cannot be loaded.

### Fixed

- Correct manually reviewed UESP links for Original Morrowind and Tamriel Rebuilt places, preserving existing dedicated Tamriel Rebuilt targets where appropriate.
- Remove the `Solstheim, ` prefix from displayed place names on both maps while retaining the Solstheim category.

## 2026-09-13

- Release 1.1.0 with Project Cyrodiil — Abecean Shores and Skyrim: Home of the Nords — Dragonstar updated to 26.09, including refreshed map tiles, location catalogs and dataset metadata.

## 2026-09-12

- Keep every marker shape at its normal size when hovered or selected, preserving label backgrounds and color highlighting. Keep wiki-link generation tools and maintainer documentation local.
- Link place-card titles to UESP in a new tab, with an underline on hover or keyboard focus. Match four saved UESP catalogs by source cell IDs, names and nearby entrances, including the dedicated Morrowind catalog for base-game regions in TR. Generate direct article URLs from full place names and map namespaces for unmatched places, and keep Azurian Isles titles unlinked.
- Make screenshot comparisons opt-in and check keyboard reachability without requiring an exact Tab sequence, keeping functional and accessibility checks in CI.
- Changed personal notes and marker edits to save only with Save, preserving recoverable drafts without interrupting typing.
- Aligned personal marker actions with Delete on the left and Save consistently on the right in both note forms, and removed coordinates from the marker card header.
- Show personal marker squares and names from zoom level 2 onward, hiding both below level 2, and limit new or renamed markers to 100 characters.
- Add a copy-link action beside place names, centering shared links on the place at the current zoom and highlighting the selected place with a cyan marker and matching label.
- Use a pointer cursor for the copy-link action and dismiss its success or error message after five seconds with a fade-out.
- Raise hovered and selected place labels above other map labels. Show a 30%-transparent background only while hovering the label text or place square, excluding background padding from hover and click targets.
- Extend map zoom to z9 using existing tiles, preserving zoom levels through z8 and adding one 2× magnification step for crowded locations without rerendering maps. Always show all place labels from z8 onward, including overlapping labels.
- Snap map zoom to whole levels after clicks, taps, wheel and pinch gestures, reaching z9 consistently and opening fractional-zoom links at the nearest available scale.
- Hide Filters and Map section controls on compact layouts up to 860px and devices with a primary coarse pointer and no hover, including landscape phones and tablets.
- Add Map settings beside Import/Export with a saved colorblind-friendly status palette based on Okabe–Ito blue and orange. Apply it immediately to markers, labels, results, legends and place cards.
- Add distinct shapes in colorblind-friendly mode: white squares for unvisited places, blue diamonds for active places, orange circles for visited places, and reddish-purple triangles for personal markers, including their labels and previews.
- Give personal marker labels the same translucent hover background and text-only hit bounds as place labels. Keep marker sizes unchanged on hover and show Saved feedback only for note edits, without flicker when changing place status.
- Dismiss the JSON backup download confirmation after five seconds with a fade-out, restarting the timeout on each successful export.

## 2026-09-09

- Use project-local rendering inputs and expand setup, contribution and platform documentation, including Unix build requirements and the current limits of Windows support.
- Allow trusted dataset review after a dataset pull request has been merged.

## 2026-09-08

- Move active map tiles from Git LFS to immutable GitHub Release packages with pinned hashes. Keep runtime JSON and metadata in Git and restore local tiles through `pnpm datasets:download`.
- Remove obsolete workflows and LFS restoration paths.
