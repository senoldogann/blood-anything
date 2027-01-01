"""V2 bounded TypeScript array-project proof, separate from the V1 profile.

Rest parameters are already packed into ordinary vectors by the source binder;
the declared transport is unchanged. Only a terminal boolean emptiness test is
added here. The original vector proof, runtime and wire helpers remain intact.
"""

from . import data_ir as ir

_ARRAY = ir.VectorT(ir.I32)


def _prove_ts_array_project_v2(
    program: ir.Program, domain: ir.TsArrayDomain
) -> tuple[ir.Shape, ir.TsArrayCertificate]:
    arity, length, maximum = ir._ts_array_domain(domain)
    ir.require(type(program) is ir.Program and type(program.functions) is tuple
               and 1 <= len(program.functions) <= 16
               and ir.index(program.root, len(program.functions)), "invalid function closure")
    root = program.functions[program.root]
    ir.require(type(root) is ir.Function, "invalid signature")
    if type(root.result) is ir.VectorT and root.result.item is ir.I32:
        # Packed-rest and ordinary vector roots have exactly the V1 semantics.
        return ir._prove_ts_array_project(program, ir.TsArrayDomain(arity, length, maximum))

    shape = ir._checked_shape(program, array_project=True)
    ir.require(root.result is ir.BOOL and type(root.body) is ir.IsEmpty,
               "V2 array-project boolean root must test vector emptiness")
    for i, fn in enumerate(program.functions):
        ir.require(1 <= len(fn.parameters) <= 2 and all(kind == _ARRAY for kind in fn.parameters),
                   "V2 array-project requires i32 vector parameters")
        if i == program.root:
            ir.require(len(fn.parameters) == arity,
                       "array-project root signature differs from declared domain")
            ir.require(shape.sorts[id(fn.body.value), fn.parameters] == _ARRAY,
                       "V2 emptiness requires an i32 vector")
            # An emptiness test may read a borrowed vector; it cannot return it.
            ir._array_fresh(fn.body.value, (False,) * len(fn.parameters))
        else:
            ir.require(fn.result == _ARRAY, "V2 array-project helpers must return i32 vectors")
            ir.require(ir._array_fresh(fn.body, (False,) * len(fn.parameters)),
                       "array-project result must be fresh")

    state = (ir.vector(_ARRAY, 0, length, ir.Fact(ir.I32, 0, maximum)),) * arity
    analysis = ir._ArrayProjectAnalysis(shape, state)
    # Charge the root visit as well as the entire normal checked vector
    # expression, including any calls and intermediate vector materialization.
    analysis.visits += 1
    ir.require(analysis.visits <= ir.MAX_VISITS, "array-project analysis work exceeds bound")
    operand, work = analysis.expression(root.body.value, state)
    fact = ir.Fact(ir.BOOL, int(operand.high == 0), int(operand.low == 0))
    footprint = ir.cells(fact)
    analysis.charge(footprint)
    work += analysis.initial_cells + 1 + footprint
    ir.require(work <= ir.MAX_WORK, "array-project root work exceeds bound")
    # Only the actual scalar return value is serialized, not its operand.
    output = len('{"schema":"bool","value":') + ir.json_bytes(fact) + 2
    ir.require(output <= ir.MAX_OUTPUT_BYTES, "typed result wire exceeds output bound")
    return shape, ir.TsArrayCertificate(work, footprint, output, analysis.materialized_cells)


def check_ts_array_project_v2(program: ir.Program, domain: ir.TsArrayDomain) -> ir.TsArrayCertificate:
    return _prove_ts_array_project_v2(program, domain)[1]


def _admit_ts_array_case_argv_v2(program: ir.Program, domain: ir.TsArrayDomain):
    """Prove once, then retain only the checked immutable primitive transport."""
    transport = ir._ts_array_domain(domain)
    certificate = check_ts_array_project_v2(program, ir.TsArrayDomain(*transport))

    def validate(argv):
        return ir._validate_ts_array_admitted(*transport, argv)

    return certificate, validate


def validate_ts_array_project_argv_v2(program: ir.Program, domain: ir.TsArrayDomain, argv):
    return _admit_ts_array_case_argv_v2(program, domain)[1](argv)


def predict_ts_array_project_v2(program: ir.Program, domain: ir.TsArrayDomain, argv):
    args = validate_ts_array_project_argv_v2(program, domain, argv)
    return ir._ArrayProjectRuntime(program).expression(program.functions[program.root].body, args)
