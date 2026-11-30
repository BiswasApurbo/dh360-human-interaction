/** Helpers that keep streamed dialogue answers attached to the right turn. */

/**
 * Consume a Server-Sent Events response. The pending event name is kept across
 * network chunks, so an `event:` line and its `data:` line may arrive separately.
 */
export async function consumeSseStream(
  response: Response,
  onEvent: (event: string, data: Record<string, unknown>) => void,
): Promise<void> {
  if (!response.body) return;
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let currentEvent = "message";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() || "";

    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed) {
        currentEvent = "message";
        continue;
      }
      if (trimmed.startsWith("event:")) {
        currentEvent = trimmed.slice(6).trim();
      } else if (trimmed.startsWith("data:")) {
        const dataStr = trimmed.slice(5).trim();
        try {
          const parsed = JSON.parse(dataStr);
          onEvent(currentEvent, parsed);
        } catch {
          // ignore malformed SSE line
        }
      }
    }
  }
}

/**
 * Decides which answer may still be spoken. Each new question takes a ticket;
 * a later question or an interrupt makes every earlier ticket stale.
 */
export function createSpeechGate() {
  let latest = 0;
  return {
    next: (): number => ++latest,
    isCurrent: (ticket: number): boolean => ticket === latest,
  };
}
