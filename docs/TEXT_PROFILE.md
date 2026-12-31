# Bounded ordered ASCII table CLI profile

The opt-in `python/ordered-ascii-table-cli/v1` profile admits a complete Python 3.12 source module that implements a particular table-driven command-line algorithm. It was independently exercised on the pinned real [nano-roman CLI](../benchmarks/nano-roman/AUTOMATIC.md), in addition to unrelated authored programs and modified tables. It is not a generic Python loop/function transpiler or an entire-package migration claim.

## Admitted complete grammar

The source adapter recognizes a typed semantic plan by matching every AST field, not by recognizing a filename, hashing a known project, matching Roman literals, or executing input. Apart from reserved builtins and `sys`, names may be alpha-renamed; bindings must remain distinct and unshadowed in their scopes. Ordinary formatting and semicolon layout are irrelevant. The following independently authored denomination-code CLI demonstrates the supported shape:

```python
import sys
symbols = "AB C".split()
weights = [1000, 1]
rows = list(zip(symbols, weights))
def encode(n):
    out = ""
    for token, weight in rows:
        count, n = divmod(int(n), weight)
        out += token * count
    return out
def decode(text):
    text = text.upper()
    position = score = 0
    for token, weight in rows:
        width = len(token)
        while text[position:position + width] == token:
            score += weight
            position += width
            if position >= len(text): break
        if position >= len(text): break
    return score
def main():
    value = " ".join(sys.argv[1:])
    if not value: return print("example usage")
    print(encode(value) if value.isdigit() else decode(value))
if __name__ == "__main__": main()
```

- Source up to 4096 UTF-8 characters, exactly this module/data-flow/control-flow shape. The literal token string uses ASCII visible tokens split by ASCII whitespace, and the literal integer list has the same length. Each table row has a nonempty token of 1–16 visible ASCII characters and a positive integer weight 1–999999; 1–32 rows. Table order and duplicates are significant. No sorting or deduplication.
- The first function performs ordered nonnegative `divmod` with positive weights and repeats tokens by quotient; the typed plan preserves the exact remainder and output. The second performs ordered prefix consumption with a positive cursor advance on every successful loop edge; it does not restart the table or validate that the entire text forms a canonical value. The source's optional initial ASCII-uppercase assignment is preserved; otherwise comparisons are exact. Malformed tails may be ignored by the source and must be treated the same way by the target.
- The entry point joins argv with a source-selected printable ASCII separator (0–8 bytes), prints a source-selected usage message (0–80 printable ASCII bytes) for empty joined input, and dispatches ASCII digits to encoding and other text to decoding. The only legal effects are the declared argv read, print, and normal exit. Unknown syntax, aliasing, shadowing, extra functions/calls, imports, and side effects block the whole source before execution.

The ordered `GreedyEncode` plan calculates a conservative maximum output length: start with remaining bound 999999, add `floor(remaining_bound / weight) * token_length` for each row, and reduce remaining bound to the smaller of its existing value and `weight - 1`. Any plan that cannot establish an output bound ≤4096 bytes is rejected. For decoded score, nonempty tokens and bounded input prove at most 64 successful matches across the entire ordered walk, so the score bound is `64 * max(weight)`, checked within signed i32. The emitter rechecks these certificates and guards native allocations and progress. Native nonnegative division/remainder matches Python in this restricted domain; negative division and arbitrary Python integer/string semantics are not generalized.

## Runtime domain and case manifest

- 0–4 arguments, each at most 64 printable ASCII characters. After the source-defined separator is inserted, joined input must be ≤64 ASCII bytes. A nonempty joined string consisting entirely of ASCII digits must have mathematical value ≤999999 (leading zeroes supported, including long zero strings).
- Other in-domain text, including signs, spaces, noncanonical prefixes and invalid tails, is processed exactly as the original algorithm. Unicode, larger values, and longer vectors or joined input are outside the profile. Manifest validation rejects those inputs **before any source or target process runs**. The generated native program explicitly returns exit 126 with a diagnostic for out-of-domain input; that behavior is not claimed equivalent to the original outside the supported domain.
- Use the existing [schema-1 case manifest](ARGV_PROFILE.md), with 1–256 distinct arguments/IDs, maximum 256 KiB manifest and UTF-8 expected stdout/stderr. This profile alone permits expected streams up to **4097 bytes** (4096 plus newline); the integer argv profile retains its smaller cap. Independent goldens enter the verifier, never the source adapter or emitter. The original must first match the expected outcomes; build once and run the same candidate on every approved case. Only every required exact match yields `verified` in the schema-2 receipt, with source, case-manifest, emitted-source, package-manifest and verified binary hashes; compiler version, execution/availability flags, per-case verdicts and explicit static bounds.

The native candidate computes input-dependent output itself, including on arguments not present in the case manifest. The local runner verifies reviewed fixtures only and does not attest target-only runtime isolation or arbitrary code sandboxing. The curated real `nano-roman` entry point has undergone exact source and license review; its independently frozen oracle and [automatic reproduction command](../benchmarks/nano-roman/AUTOMATIC.md) are preserved separately from the manually written baseline. Do not apply that approval to arbitrary downloaded projects.
