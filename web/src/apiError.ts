/** A request the service did not answer. What it says comes from the service in its own words; the
 * `code` and `params` beside it name the kind of error, so that the page can say it in the reader's
 * language. A request that failed without an answer from the service has no code. */
export class ApiError extends Error {
  readonly status: number;
  /** The service's stable name for this error, when it gave one. */
  readonly code?: string;
  /** What the service's message was filled with. */
  readonly params: Record<string, string | number>;

  constructor(message: string, status = 0, code?: string, params?: Record<string, unknown>) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.params = Object.fromEntries(
      Object.entries(params ?? {}).map(([key, value]) => [key, typeof value === 'number' ? value : String(value)]),
    );
  }

  /** The error a response carries, or undefined when the response is not one this understands. */
  static async from(response: Response): Promise<ApiError | undefined> {
    let body: unknown;
    try {
      body = await response.json();
    } catch {
      return undefined;
    }
    return ApiError.of(body, response.status, response.statusText);
  }

  /** The error in a response body or a stream event, by the service's shape: `detail`, `code` and
   * `params`, or an event's `error` with its code beside it. */
  static of(body: unknown, status = 0, statusText = ''): ApiError | undefined {
    if (!body || typeof body !== 'object') return undefined;
    const record = body as Record<string, unknown>;
    const detail = record.detail ?? record.error;
    if (detail === undefined && record.code === undefined) return undefined;
    const message = typeof detail === 'string' ? detail : detail === undefined ? `${status} ${statusText}`.trim() : JSON.stringify(detail);
    return new ApiError(message, status, typeof record.code === 'string' ? record.code : undefined,
      record.params && typeof record.params === 'object' ? (record.params as Record<string, unknown>) : undefined);
  }
}

/** The message of anything thrown, for where it is only shown as it is. */
export function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
