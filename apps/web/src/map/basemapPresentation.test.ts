import type { TilePyramid } from '@morrowind-map/contracts';
import { describe, expect, it } from 'vitest';
import {
  BASEMAP_BRIGHTNESS_FACTOR,
  BASEMAP_CONTRAST_FACTOR,
  createOverscaledViewResolutions,
  makeRenderedPixelsOpaque,
  requiresRuntimeBasemapAdjustment,
} from './basemapPresentation';
import { createTes3TileGrid } from './sparseTiles';

const HASH = '0'.repeat(64);

function pyramid(): TilePyramid {
  return {
    id: 'poison-song-26.08.basemap',
    regionIds: ['vvardenfell'],
    kind: 'xyz-pyramid',
    urlTemplate: '/tiles/{z}/{x}/{y}.webp',
    mediaType: 'image/webp',
    tileSize: 512,
    extent: [-229_376, -475_136, 409_600, 278_528],
    origin: [-229_376, 278_528],
    resolutions: [2_048, 1_024, 512, 256, 128, 64, 32, 16],
    minZoom: 0,
    maxZoom: 7,
    sparse: true,
    coverage: {
      url: '/tile-coverage.json',
      mediaType: 'application/json',
      sha256: HASH,
      bytes: 1,
    },
    qualityReport: {
      url: '/basemap-audit.json',
      mediaType: 'application/json',
      sha256: HASH,
      bytes: 1,
    },
    derivation: {
      kind: 'cross-shard-seam-stabilization',
      version: 'test-v1',
      sourceInventorySha256: HASH,
      implementationSha256: HASH,
      receipt: {
        url: '/seam-stabilization.json',
        mediaType: 'application/json',
        sha256: HASH,
        bytes: 1,
      },
    },
    integrity: {
      tileCount: 1,
      totalBytes: 1,
      inventorySha256: HASH,
      inventoryFileSha256: HASH,
      provenanceFingerprint: HASH,
      planFingerprint: HASH,
      profileFingerprint: HASH,
      rendererFingerprint: HASH,
      productionSourceFingerprint: HASH,
      assetTreeFingerprint: HASH,
      inputFingerprint: HASH,
    },
  };
}

describe('basemap presentation preview', () => {
  it('keeps the same view through z9 while using finer source tiles when available', () => {
    const sourcePyramid = pyramid();
    const viewResolutions = createOverscaledViewResolutions(sourcePyramid);
    const sourceGrid = createTes3TileGrid(sourcePyramid);

    expect(viewResolutions).toHaveLength(10);
    expect(viewResolutions.slice(0, 8)).toEqual(sourcePyramid.resolutions);
    expect(viewResolutions[8]).toBeCloseTo(16 / 1.1);
    expect(viewResolutions[9]).toBeCloseTo(16 / 2.2);
    expect(sourceGrid.getMaxZoom()).toBe(7);
    for (const resolution of viewResolutions.slice(8)) {
      expect(sourceGrid.getZForResolution(resolution)).toBe(7);
    }

    const seaOfDestiny = {
      ...sourcePyramid,
      id: 'sea-of-destiny-1.1c.basemap',
      regionIds: ['sea-of-destiny'],
      resolutions: [...sourcePyramid.resolutions, 8],
      maxZoom: 8,
    };
    const detailedView = createOverscaledViewResolutions(seaOfDestiny);
    const detailedGrid = createTes3TileGrid(seaOfDestiny);
    expect(detailedView).toEqual(viewResolutions);
    expect(detailedView.slice(7).map((resolution) => detailedGrid.getZForResolution(resolution)))
      .toEqual([7, 7, 8]);
  });

  it('uses the conservative visual grade selected for the preview', () => {
    expect(BASEMAP_CONTRAST_FACTOR).toBeCloseTo(102 / 108);
    expect(BASEMAP_BRIGHTNESS_FACTOR).toBe(1.1);
  });

  it('keeps legacy runtime correction but skips it for baked V4 tiles', () => {
    const legacy = pyramid();
    const baked: TilePyramid = {
      ...legacy,
      presentation: {
        gradeVersion: 'mim-opaque-v4',
        alphaMode: 'binary-nonzero',
        colorGrade: 'baked',
      },
    };

    expect(requiresRuntimeBasemapAdjustment(legacy)).toBe(true);
    expect(requiresRuntimeBasemapAdjustment(baked)).toBe(false);
  });

  it('makes rendered pixels opaque while retaining transparent sparse holes', () => {
    const pixels = new Uint8ClampedArray([
      10, 20, 30, 0,
      40, 50, 60, 1,
      70, 80, 90, 109,
      100, 110, 120, 255,
    ]);

    makeRenderedPixelsOpaque(pixels);

    expect([...pixels]).toEqual([
      10, 20, 30, 0,
      40, 50, 60, 255,
      70, 80, 90, 255,
      100, 110, 120, 255,
    ]);
  });
});
