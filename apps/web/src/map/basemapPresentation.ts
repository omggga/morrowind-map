import type { TilePyramid } from '@morrowind-map/contracts';
import ImageTile from 'ol/ImageTile.js';
import type Tile from 'ol/Tile.js';
import TileState from 'ol/TileState.js';
import { createTes3Resolutions } from './sparseTiles';

export const BASEMAP_INITIAL_OVERSCALE = 1.1;
const BASEMAP_OVERSCALE_START_ZOOM = 8;
export const BASEMAP_MAX_VIEW_ZOOM = 9;
export const BASEMAP_CONTRAST_FACTOR = 102 / 108;
export const BASEMAP_BRIGHTNESS_FACTOR = 1.1;

export function requiresRuntimeBasemapAdjustment(pyramid: TilePyramid): boolean {
  return pyramid.presentation?.colorGrade !== 'baked';
}

export function createOverscaledViewResolutions(
  pyramid: TilePyramid,
  scale = BASEMAP_INITIAL_OVERSCALE,
): number[] {
  const resolutions = createTes3Resolutions(pyramid);
  // Shared links use z7 as the base for z8 and z9 even when the XYZ grid has finer tiles.
  const viewResolutions = resolutions.slice(0, BASEMAP_OVERSCALE_START_ZOOM);
  const baseResolution = viewResolutions.at(-1);

  if (baseResolution === undefined || !Number.isFinite(scale) || scale <= 1) {
    return resolutions;
  }

  viewResolutions.push(baseResolution / scale);
  while (viewResolutions.length <= BASEMAP_MAX_VIEW_ZOOM) {
    viewResolutions.push(viewResolutions[viewResolutions.length - 1]! / 2);
  }
  return viewResolutions;
}

export function makeRenderedPixelsOpaque(pixels: Uint8ClampedArray): void {
  for (let alphaIndex = 3; alphaIndex < pixels.length; alphaIndex += 4) {
    if (pixels[alphaIndex] !== 0) {
      pixels[alphaIndex] = 255;
    }
  }
}

export function loadOpaqueImageTile(tile: Tile, src: string): void {
  const imageTile = tile as ImageTile;
  const image = new Image();

  image.onload = () => {
    const canvas = document.createElement('canvas');
    canvas.width = image.naturalWidth;
    canvas.height = image.naturalHeight;
    const context = canvas.getContext('2d', { willReadFrequently: true });

    if (!context) {
      imageTile.setImage(image);
      return;
    }

    try {
      context.drawImage(image, 0, 0);
      const frame = context.getImageData(0, 0, canvas.width, canvas.height);
      makeRenderedPixelsOpaque(frame.data);
      context.putImageData(frame, 0, 0);
      imageTile.setImage(canvas);
    } catch {
      imageTile.setImage(image);
    }
  };
  image.onerror = () => imageTile.setState(TileState.ERROR);
  image.src = src;
}
