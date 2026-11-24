// Fixture (negative: FETCH-HOME). A widget calling `fetch(` and opening an
// `EventSource` directly. Network calls originate only in `shared/api/`; this
// file must produce one FETCH-HOME finding per usage below.
export async function load(): Promise<unknown> {
  const response = await fetch("/api/state");
  return response.json();
}

export function stream(): EventSource {
  return new EventSource("/api/events");
}
