/** Ошибки HTTP/API SaltTalk с сохранением структурированного тела FastAPI. */
export class SaltTalkApiError extends Error {
  readonly status: number;
  readonly body: unknown;

  constructor(message: string, status: number, body: unknown) {
    super(message);
    this.name = 'SaltTalkApiError';
    this.status = status;
    this.body = body;
    Object.setPrototypeOf(this, new.target.prototype);
  }

  /** Структурированное поле detail из тела FastAPI, если оно есть. */
  get detail(): unknown {
    if (typeof this.body === 'object' && this.body !== null && 'detail' in this.body) {
      return (this.body as { detail: unknown }).detail;
    }
    return null;
  }
}

/** Запрос отменён пользователем через AbortSignal; это не сетевая и не HTTP-ошибка. */
export class SaltTalkAbortError extends Error {
  constructor(message = 'Запрос отменён.') {
    super(message);
    this.name = 'AbortError';
    Object.setPrototypeOf(this, new.target.prototype);
  }
}
