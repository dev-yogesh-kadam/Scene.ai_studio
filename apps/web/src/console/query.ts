// The way to the query client (queryHost.tsx) without loading it with the console's first load (Task 45).

export const loadQueryHost = () => import('./queryHost');

/** Every section's queries asked again (the console's refresh, a live change). */
export const refreshSections = () =>
  loadQueryHost().then((host) => host.client.invalidateQueries({ queryKey: ['console'] }));
