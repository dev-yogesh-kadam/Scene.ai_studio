// Studio status and project assets.
import { request } from './client';
import type { Announcement, KitEntry, Status } from '../types/api';

export function status() {
  return request<Status>('/api/status');
}

export function announcement() {
  return request<Announcement>('/api/announcement');
}

/** A module's NeuralCore: its cast, places, props and styles the agent keeps the same. */
export function kit(project: number) {
  return request<{ entries: KitEntry[] }>(`/api/kit?project=${project}`);
}
