export function count(values: readonly number[]): number {
    let total = 0;
    for (let i = 0; i < values.length; i++) {
        total += 1;
    }
    return total;
}
