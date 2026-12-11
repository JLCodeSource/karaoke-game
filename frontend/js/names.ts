// Names of singers are the same whatever their case: "ann" and "Ann" are one singer.

export const sameName = (a: string, b: string): boolean => a.toLowerCase() === b.toLowerCase();
