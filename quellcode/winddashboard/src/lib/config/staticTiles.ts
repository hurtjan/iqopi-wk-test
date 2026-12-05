// Statische Testseite (GitHub Pages): Kacheln kommen aus PMTiles-Dateien unter
// <base>/tiles/ (Zuordnung in tiles/index.json), die Bestandsanlagen werden
// aus data/osm_turbines.json zu Kacheln gerechnet. Nur aktiv mit
// PUBLIC_STATIC_TILES=1; sonst bleibt alles wie im Dashboard.
import { base } from '$app/paths';
import { PMTiles } from 'pmtiles';
import geojsonvt from 'geojson-vt';
import { fromGeojsonVt } from 'vt-pbf';

export const STATIC_SCHEME = 'wkpm';
const URL_RE = /\/data\/([^/]+)\/(\d+)\/(\d+)\/(\d+)\.\w+$/;

type Entry = { file: string; minzoom: number; maxzoom: number };
let index: Promise<Record<string, Entry[]>> | null = null;
const archives = new Map<string, PMTiles>();
let turbIndex: Promise<ReturnType<typeof geojsonvt>> | null = null;

const root = () => `${location.origin}${base}`;

async function turbineTile(z: number, x: number, y: number): Promise<ArrayBuffer> {
	turbIndex ??= fetch(`${root()}/data/osm_turbines.json`)
		.then((r) => r.json())
		.then((g) => geojsonvt(g, { maxZoom: 14, indexMaxZoom: 8 }));
	const tile = (await turbIndex).getTile(z, x, y);
	if (!tile) return new ArrayBuffer(0);
	const buf = fromGeojsonVt({ existing_turbines: tile }, { version: 2 });
	return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength) as ArrayBuffer;
}

async function pmTile(id: string, z: number, x: number, y: number): Promise<ArrayBuffer> {
	index ??= fetch(`${root()}/tiles/index.json`).then((r) => r.json());
	const entries = (await index)[id.replace(/_v\d+$/, '')] ?? [];
	const e = entries.find((en) => z >= en.minzoom && z <= en.maxzoom);
	if (!e) return new ArrayBuffer(0);
	let a = archives.get(e.file);
	if (!a) archives.set(e.file, (a = new PMTiles(`${root()}/tiles/${e.file}`)));
	const t = await a.getZxy(z, x, y);
	return t ? t.data : new ArrayBuffer(0);
}

/** Kachel zu einer wkpm://-URL (auch für fetch-Aufrufer ohne MapLibre). */
export async function staticTile(url: string): Promise<ArrayBuffer> {
	const m = URL_RE.exec(url);
	if (!m) return new ArrayBuffer(0);
	const [, id, z, x, y] = m;
	return id === 'windkraft_turbines' ? turbineTile(+z, +x, +y) : pmTile(id, +z, +x, +y);
}

let registered = false;
export function registerStaticProtocol(maplibregl: { addProtocol: (n: string, f: (p: { url: string }) => Promise<{ data: ArrayBuffer }>) => void }) {
	if (registered) return;
	registered = true;
	maplibregl.addProtocol(STATIC_SCHEME, async (p) => ({ data: await staticTile(p.url) }));
}
