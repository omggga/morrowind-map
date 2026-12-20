import { readFileSync } from 'node:fs';
import { resolve, sep } from 'node:path';
import { expect, test } from '@playwright/test';

import type {
  DatasetIndex, DatasetManifest, LocationCatalog, PlaceLocaleCatalog,
} from '../../packages/contracts/src/types';

const configuredRoot = process.env.MORROWIND_RENDER_PUBLIC_ROOT;
const root = resolve(configuredRoot ?? 'apps/web/public');

function readPublic<T>(url: string): T {
  const path = resolve(root, `.${url}`);
  if (!url.startsWith('/datasets/') || !path.startsWith(`${root}${sep}`)) {
    throw new Error(`Candidate URL escapes its public root: ${url}`);
  }
  return JSON.parse(readFileSync(path, 'utf8')) as T;
}

const entries = configuredRoot
  ? readPublic<DatasetIndex>('/datasets/index.json').datasets
  : [];

test('rendered candidate gate requires an explicit public tree', () => {
  test.skip(!configuredRoot, 'Used by the local render workflow.');
  expect(entries.length).toBeGreaterThanOrEqual(2);
  expect(entries.length).toBeLessThanOrEqual(6);
  const keys = entries.map((entry) => readPublic<DatasetManifest>(entry.manifestUrl).mapKey);
  expect(new Set(keys).size).toBe(entries.length);
  expect(keys).toContain('original');
  expect(keys).toContain('tamriel-rebuilt');
});

for (const entry of entries) {
  test(`renders and searches candidate ${entry.datasetId}`, async ({ page }, testInfo) => {
    const manifest = readPublic<DatasetManifest>(entry.manifestUrl);
    const english = manifest.artifacts.locales.find(({ locale }) => locale === 'en');
    if (!manifest.artifacts.locations || !english?.artifact || !manifest.artifacts.tiles) {
      throw new Error('A rendered candidate must contain a catalog, English locale and basemap');
    }
    const locations = readPublic<LocationCatalog>(manifest.artifacts.locations.url);
    const locale = readPublic<PlaceLocaleCatalog>(english.artifact.url);
    const selected = locations.places.find((place) =>
      locale.places.some((name) => name.placeId === place.id && name.name.trim().length > 0));
    expect(selected).toBeDefined();
    const name = locale.places.find((place) => place.placeId === selected!.id)!.name;
    const failures: string[] = [];
    const external: string[] = [];
    await page.route('**/*', async (route) => {
      const url = new URL(route.request().url());
      if (url.hostname !== '127.0.0.1' && url.hostname !== 'localhost') {
        external.push(url.origin);
        await route.abort();
      } else {
        await route.continue();
      }
    });
    page.on('response', (response) => {
      if (response.status() >= 400 && response.url().includes('/datasets/')) failures.push(response.url());
    });
    const query = new URLSearchParams({
      dataset: entry.datasetId, region: 'all',
      x: String(selected!.mapPosition[0]), y: String(selected!.mapPosition[1]),
      z: String(Math.max(5, selected!.minZoom)), place: selected!.id,
    });
    await page.goto(`/?${query}`);
    const map = page.getByLabel('Interactive map in TES3 world coordinates');
    await expect(map).toBeVisible();
    await page.getByRole('button', { name: 'Reject', exact: true }).click();
    await expect(page.getByRole('heading', { name, exact: true })).toBeVisible();
    await page.getByRole('searchbox', { name: 'Find a place' }).fill(name);
    await expect(page.locator('button.place-result--selected')).toContainText(name);
    await expect.poll(() => page.locator('.dataset-basemap-layer canvas').evaluateAll((elements) =>
      elements.some((element) => {
        const canvas = element as HTMLCanvasElement;
        const context = canvas.getContext('2d');
        if (!context || !canvas.width || !canvas.height) return false;
        const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
        for (let offset = 3; offset < pixels.length; offset += 64) {
          if ((pixels[offset] ?? 0) > 0) return true;
        }
        return false;
      }))
    ).toBe(true);

    // At the same public z9 scale, each map must request its finest native XYZ tiles.
    const nativeZoom = manifest.map.tileGrid.resolutions.length - 1;
    expect([7, 8]).toContain(nativeZoom);
    const settlement = locations.places.find((place) => place.type === 'settlement') ?? selected!;
    const regar = manifest.mapKey === 'sea-of-destiny';
    const [x, y]: readonly [number, number] = regar
      ? [-38.5 * manifest.map.projection.cellSize, -28.5 * manifest.map.projection.cellSize]
      : settlement.mapPosition;
    if (regar) expect(nativeZoom).toBe(8);
    query.delete('place');
    query.set('x', String(Math.round(x)));
    query.set('y', String(Math.round(y)));
    query.set('z', '9');
    const detailedTile = page.waitForResponse((response) =>
      response.ok() && response.url().includes(`/datasets/generated/${entry.datasetId}/`) &&
      response.url().includes(`/tiles/${nativeZoom}/`));
    await page.goto(`/?${query}`);
    await detailedTile;
    await expect(map).toHaveAttribute('data-view-z', '9');
    await expect(map).toHaveAttribute('data-view-x', query.get('x')!);
    await expect(map).toHaveAttribute('data-view-y', query.get('y')!);
    await expect(map).toHaveAttribute('data-basemap-loaded', /^[1-9]\d*$/);
    await expect(map).toHaveAttribute('data-basemap-pending', '0');
    await page.screenshot({ path: testInfo.outputPath(`${manifest.mapKey}${regar ? '-regar' : ''}-z9.png`) });
    expect(failures).toEqual([]);
    expect(external).toEqual([]);
  });
}

const provinceTitles: Partial<Record<DatasetManifest['mapKey'], string>> = {
  'project-cyrodiil': 'Project Cyrodiil',
  'home-of-nords': 'Skyrim: Home of the Nords',
  'azurian-isles': 'Lyithdonea',
  'sea-of-destiny': 'Sea of Destiny',
};

for (const province of entries) {
  const manifest = readPublic<DatasetManifest>(province.manifestUrl);
  const project = provinceTitles[manifest.mapKey];
  if (!project) continue;
  const title = manifest.mapKey === 'sea-of-destiny' ? project : `${project} — ${manifest.release.name}`;
  test(`opens ${manifest.mapKey} closer without a redundant region filter and preserves shared views`, async ({ page }, testInfo) => {
    await page.goto('/');
    await page.getByRole('button', { name: 'Reject', exact: true }).click();
    await page.getByRole('button', {
      name: `Open map: ${title}`,
    }).click();
    const map = page.getByLabel('Interactive map in TES3 world coordinates');
    await expect(map).toHaveAttribute('data-view-z', '4');
    await expect(map).toHaveAttribute('data-view-x', String(manifest.map.projection.center[0]));
    await expect(map).toHaveAttribute('data-view-y', String(manifest.map.projection.center[1]));
    await expect(page.getByRole('group', { name: 'Map section', exact: true })).toHaveCount(0);
    await expect(map).toHaveAttribute('data-basemap-loaded', /^[1-9]\d*$/);
    await expect(map).toHaveAttribute('data-basemap-pending', '0');
    await page.screenshot({ path: testInfo.outputPath(`${manifest.mapKey}-default.png`) });

    const query = new URLSearchParams({
      dataset: province.datasetId, region: 'all',
      x: String(manifest.map.projection.center[0]),
      y: String(manifest.map.projection.center[1]), z: '5',
    });
    await page.goto(`/?${query}`);
    await expect(map).toHaveAttribute('data-view-z', '5');
  });
}
