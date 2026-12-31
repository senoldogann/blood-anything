function nextValue(x: number): number {
    return x + 1;
}

export function weighted(a: number, b: number): number {
    const shifted = nextValue(a);
    return shifted * b;
}
