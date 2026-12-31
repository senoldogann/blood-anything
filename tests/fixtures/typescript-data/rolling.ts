export function rolling(values: readonly number[]): number {
    let total = 0;
    for (let i = 0; i < values.length; i++) {
        total = total * 2 + values[i];
    }
    return total;
}
