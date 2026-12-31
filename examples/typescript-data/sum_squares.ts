function square(x: number): number {
    return x * x;
}

export function sumSquares(values: readonly number[]): number {
    let total = 0;
    for (let i = 0; i < values.length; i++) {
        total += square(values[i]);
    }
    return total;
}
