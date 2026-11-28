import { invoke, convertFileSrc } from '@tauri-apps/api/core';

export interface PhotoTag {
  name: string;
  inferred: boolean;
  score: number;
}
export interface Tag {
  name: string;
  count: number;
  inferred: boolean;
}
export interface PhotoLocation {
  lat: number;
  lon: number;
  source: 'exif' | 'video' | 'manual';
  label: string;
  placeId: number | null;
}
export interface Photo {
  id: number;
  name: string;
  path: string;
  folder: string;
  captured: string;
  width: number;
  height: number;
  bytes: number;
  format: string;
  videoId?: number;
  duration?: number;
  tags?: PhotoTag[];
  location?: PhotoLocation | null;
}
export interface Root {
  id: number;
  path: string;
  mode: 'index' | 'copy';
  destination?: string;
  lastError?: string | null;
}
export interface Folder {
  path: string;
  count: number;
}
export interface Album {
  id: number;
  name: string;
  count: number;
  coverId: number | null;
  personIds: number[];
  peopleMode?: 'any' | 'all';
  tags?: string[];
  dateFrom?: string;
  dateTo?: string;
}
export interface Person {
  id: number;
  name: string;
  faceId: number;
  coverFaceId: number | null;
  count: number;
}
export interface PersonSuggestions {
  id: number;
  newCount: number;
  count: number;
}
export interface SuggestionSummary {
  totalNew: number;
  totalPending: number;
  people: PersonSuggestions[];
}
export interface Face {
  id: number;
  photoId: number;
  name: string;
  captured: string;
}
export interface Pair {
  a: Photo;
  b: Photo;
}
export interface Job {
  state: 'running' | 'idle' | 'paused' | 'error';
  phase: string;
  done: number;
  total: number;
  errors: number;
  message: string;
}
export interface Library {
  total: number;
  roots: Root[];
  job: Job;
  people: number;
  exact: number;
  similar: number;
}
export interface Page<T> {
  items: T[];
  total: number;
}
export type View =
  | 'timeline'
  | 'memories'
  | 'albums'
  | 'people'
  | 'places'
  | 'folders'
  | 'duplicates'
  | 'tags';
export type MapPoint = [
  id: number,
  lat: number,
  lon: number,
  favourite: number,
  place: number | null,
];
export interface PlaceCount {
  id: number;
  label: string;
  town: string;
  region: string;
  country: string;
  n: number;
  lat: number;
  lon: number;
  cover: number;
}
export interface CountryCount {
  country: string;
  country_code: string;
  n: number;
  lat: number;
  lon: number;
  cover: number;
}
export interface PlacesSummary {
  countries: CountryCount[];
  places: PlaceCount[];
  missing: number;
  pending: number;
  unreadable: number;
}
export interface PlaceHit {
  label: string;
  lat: number;
  lon: number;
  id?: number;
  n?: number;
}
export interface Focus {
  lat: number;
  lon: number;
  zoom?: number;
  place?: number;
  label?: string;
}
export type Warn = (error: unknown) => void;
export type PhotoRef = Pick<Photo, 'id'>;
export type Inspect = (id: number, items?: PhotoRef[]) => void;
export const call = <T>(method: string, params: Record<string, unknown> = {}) =>
  invoke<T>('api', { method, params });
export const chooseFolder = () => invoke<string | null>('pick_folder');
export const revealPhoto = (id: number) => invoke<void>('reveal_photo', { id });
export const media = (kind: 'thumb' | 'face' | 'preview' | 'video', id: number, revision = 0) =>
  convertFileSrc(kind + '/' + id, 'stillmedia') + (revision ? '?v=' + revision : '');
const units = [
  { size: 1e9, label: 'GB' },
  { size: 1e6, label: 'MB' },
  { size: 1e3, label: 'kB' },
  { size: 1, label: 'B' },
];
const sizeNumber = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 1 });
export function formatBytes(n: number) {
  const unit = units.find((u) => n >= u.size) || units[3];
  return sizeNumber.format(n / unit.size) + ' ' + unit.label;
}
export const fileName = (path: string) => path.split(/[\\/]/).filter(Boolean).at(-1) || path;
export function dayLabel(
  iso: string,
  options: Intl.DateTimeFormatOptions = { day: 'numeric', month: 'long', year: 'numeric' },
) {
  const day = iso.slice(0, 10);
  const date = new Date(day + 'T12:00:00');
  return Number.isNaN(date.getTime()) ? 'Unknown date' : date.toLocaleDateString('en-GB', options);
}
export function explain(error: unknown) {
  return error instanceof Error
    ? error.message
    : String(error || 'The operation could not be completed.');
}
export const num = (n: number) => n.toLocaleString('en-GB');
export const countLabel = (n: number, word: string, plural = word + 's') =>
  num(n) + ' ' + (n === 1 ? word : plural);
export const matchLabel = (n: number) => num(n) + (n === 1 ? ' match' : ' matches');
export interface MemoryCard {
  key: string;
  kind: 'on-this-day' | 'over-the-years' | 'people' | 'trip' | 'year';
  title: string;
  subtitle: string;
  coverId: number;
  photoIds: number[];
  count: number;
  dateFrom: string;
  dateTo: string;
}
export interface MemoriesResult {
  today: string;
  strip: MemoryCard[];
  groups: { title: string; cards: MemoryCard[] }[];
}
/** Run at most once per `ms`: a burst of requests collapses into one trailing run.
 *  `request(true)` runs straight away, for changes the person made themselves. */
export function throttle(run: () => void, ms: number) {
  let last = 0,
    timer: ReturnType<typeof setTimeout> | undefined;
  return {
    request(now = false) {
      clearTimeout(timer);
      timer = setTimeout(
        () => {
          last = Date.now();
          run();
        },
        now ? 0 : Math.max(0, last + ms - Date.now()),
      );
    },
    cancel() {
      clearTimeout(timer);
    },
  };
}

/** The local calendar day, so memories follow the owner's clock. Tests may pin it. */
export function today() {
  const pinned = (window as unknown as { __stillroomToday?: string }).__stillroomToday;
  if (pinned) return pinned;
  const d = new Date();
  return (
    d.getFullYear() +
    '-' +
    String(d.getMonth() + 1).padStart(2, '0') +
    '-' +
    String(d.getDate()).padStart(2, '0')
  );
}
