// Fixture (clean): the only place a network call may originate. Both `fetch(`
// and `new EventSource(` are legal here.
export async function getState(): Promise<unknown> {
  const response = await fetch("/api/state");
  return response.json();
}

export function openStream(): EventSource {
  return new EventSource("/api/events");
}
