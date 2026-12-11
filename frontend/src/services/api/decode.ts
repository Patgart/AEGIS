/** Strict JSON decoders shared by the API modules: any unexpected shape throws. */

export type Page<T> = { items: T[]; cursor: string | null };

export function object(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new TypeError("Expected object");
  return value as Record<string, unknown>;
}

export function string(value: unknown): string {
  if (typeof value !== "string") throw new TypeError("Expected string");
  return value;
}

export function identifier(value: unknown): string {
  const id = string(value);
  if (!/^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(id)) throw new TypeError("Expected identifier");
  return id;
}

export function nullableString(value: unknown) {
  return value === null ? null : string(value);
}

export function list<T>(value: unknown, decode: (item: unknown) => T): T[] {
  if (!Array.isArray(value)) throw new TypeError("Expected array");
  return value.map(decode);
}

export function choice<T extends string>(value: unknown, allowed: readonly T[]): T {
  const item = allowed.find((entry) => entry === value);
  if (item === undefined) throw new TypeError("Unexpected value");
  return item;
}

export function page<T>(decode: (value: unknown) => T) {
  return (value: unknown): Page<T> => {
    const data = object(value);
    return { items: list(data.items, decode), cursor: nullableString(data.next_cursor) };
  };
}

