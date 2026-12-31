"""Source-independent structured IR and finite abstract verifier.

This deliberately bounded frontend admits bounded integer
CLI code with pure functions and statically decreasing nonnegative while ranks.
The checked source grammar is separate from IR structure and semantic checks.
"""

from __future__ import annotations

from dataclasses import dataclass
import operator

from .python_source import I32_MIN, I32_MAX, UnsupportedSource

MAX_ARGS = 4
MAX_ARG_VALUE = 9999
MAX_FUNCTIONS = 16
MAX_LOCALS = 32
MAX_RANGE = 64
MAX_NODES = 1024
MAX_DEPTH = 32
MAX_FIXPOINTS = 32
MAX_ANALYSIS_VISITS = 50_000
MAX_STEPS = 200_000
MAX_OUTPUT_BYTES = 4096


@dataclass(frozen=True, slots=True)
class Domain:
    arg_count: int
    max_arg_value: int


@dataclass(frozen=True, slots=True)
class IntLiteral:
    value: int


@dataclass(frozen=True, slots=True)
class Ref:
    slot: int


@dataclass(frozen=True, slots=True)
class Arg:
    index: int  # zero-based, excluding process name


@dataclass(frozen=True, slots=True)
class Unary:
    op: str
    operand: Expr


@dataclass(frozen=True, slots=True)
class Binary:
    op: str
    left: Expr
    right: Expr


@dataclass(frozen=True, slots=True)
class Compare:
    op: str
    left: Expr
    right: Expr


@dataclass(frozen=True, slots=True)
class Call:
    function: int
    args: tuple[Expr, ...]


Expr = IntLiteral | Ref | Arg | Unary | Binary | Compare | Call


@dataclass(frozen=True, slots=True)
class Assign:
    targets: tuple[int, ...]
    values: tuple[Expr, ...]


@dataclass(frozen=True, slots=True)
class If:
    test: Expr
    when_true: Block
    when_false: Block


@dataclass(frozen=True, slots=True)
class While:
    test: Expr
    body: Block


@dataclass(frozen=True, slots=True)
class ForRange:
    slot: int
    count: int
    body: Block


@dataclass(frozen=True, slots=True)
class Return:
    expression: Expr


@dataclass(frozen=True, slots=True)
class Print:
    expression: Expr


@dataclass(frozen=True, slots=True)
class Exit:
    expression: Expr


Statement = Assign | If | While | ForRange | Return | Print | Exit
Block = tuple[Statement, ...]


@dataclass(frozen=True, slots=True)
class Function:
    parameters: int
    slots: int
    body: Block


@dataclass(frozen=True, slots=True)
class Program:
    domain: Domain
    functions: tuple[Function, ...]
    entry_slots: int
    entry: Block


@dataclass(frozen=True, slots=True)
class Certificate:
    # Upper bounds on visits to IR expression/statement nodes and bytes written.
    # These are not wall-clock latency or proof of a sandbox.
    max_steps: int
    max_output_bytes: int


_ARITHMETIC = {"+", "-", "*", "//", "%"}
_COMPARE = {"==", "!=", "<", "<=", ">", ">="}
_COMPARE_OP = {"==": operator.eq, "!=": operator.ne, "<": operator.lt,
               "<=": operator.le, ">": operator.gt, ">=": operator.ge}
_INVERSE = {"==": "!=", "!=": "==", "<": ">=", "<=": ">", ">": "<=", ">=": "<"}
_REVERSE = {"==": "==", "!=": "!=", "<": ">", "<=": ">=", ">": "<", ">=": "<="}


def _index(value: object, limit: int) -> bool:
    return type(value) is int and 0 <= value < limit


def _integer(value: object) -> bool:
    return type(value) is int and I32_MIN <= value <= I32_MAX


def _domain(domain: Domain) -> None:
    if (type(domain) is not Domain or type(domain.arg_count) is not int
            or not 0 <= domain.arg_count <= MAX_ARGS or type(domain.max_arg_value) is not int
            or not 0 <= domain.max_arg_value <= MAX_ARG_VALUE):
        raise UnsupportedSource("invalid bounded input domain")


def _rank_slot(test: Expr) -> int:
    if type(test) is Compare:
        if type(test.left) is Ref and type(test.right) is IntLiteral and test.right.value == 0 and test.op in (">", "!="):
            return test.left.slot
        if type(test.left) is IntLiteral and test.left.value == 0 and type(test.right) is Ref and test.op in ("<", "!="):
            return test.right.slot
    raise UnsupportedSource("while requires a supported nonnegative rank guard")


def _terminal(statement: Statement) -> bool:
    if type(statement) in (Return, Exit):
        return True
    if type(statement) is If:
        return bool(statement.when_true and statement.when_false
                    and _terminal(statement.when_true[-1]) and _terminal(statement.when_false[-1]))
    return False


class _Shape:
    """Validate every node, even in an unreachable branch, before analysis."""

    def __init__(self, program: Program):
        self.program = program
        self.nodes = 0
        self.edges: dict[int | None, set[int]] = {None: set()}

    def visit(self, depth: int) -> None:
        self.nodes += 1
        if depth > MAX_DEPTH or self.nodes > MAX_NODES:
            raise UnsupportedSource("structured IR exceeds analysis size/depth")

    def need(self, expr: Expr, slots: int, owner: int | None, depth: int, kind: str) -> None:
        if self.expression(expr, slots, owner, depth) != kind:
            raise UnsupportedSource(f"expected {kind} IR expression")

    def expression(self, expr: Expr, slots: int, owner: int | None, depth: int) -> str:
        self.visit(depth)
        match expr:
            case IntLiteral(value) if type(expr) is IntLiteral and _integer(value):
                return "integer"
            case Ref(slot) if type(expr) is Ref and _index(slot, slots):
                return "integer"
            case Arg(index) if type(expr) is Arg and owner is None and _index(index, self.program.domain.arg_count):
                return "integer"
            case Unary(op, operand) if type(expr) is Unary and type(op) is str and op in ("+", "-"):
                self.need(operand, slots, owner, depth + 1, "integer")
                return "integer"
            case Binary(op, left, right) if type(expr) is Binary and type(op) is str and op in _ARITHMETIC:
                self.need(left, slots, owner, depth + 1, "integer")
                self.need(right, slots, owner, depth + 1, "integer")
                return "integer"
            case Compare(op, left, right) if type(expr) is Compare and type(op) is str and op in _COMPARE:
                self.need(left, slots, owner, depth + 1, "integer")
                self.need(right, slots, owner, depth + 1, "integer")
                return "boolean"
            case Call(function, args) if type(expr) is Call and _index(function, len(self.program.functions)) and type(args) is tuple:
                if len(args) != self.program.functions[function].parameters:
                    raise UnsupportedSource("function arity mismatch")
                self.edges[owner].add(function)
                for argument in args:
                    self.need(argument, slots, owner, depth + 1, "integer")
                return "integer"
        raise UnsupportedSource("invalid or unsupported IR expression/effect")

    def block(self, body: Block, slots: int, owner: int | None, depth: int, in_loop: bool = False) -> None:
        self.visit(depth)
        if type(body) is not tuple:
            raise UnsupportedSource("block must be an immutable statement tuple")
        terminal = False
        for statement in body:
            if terminal:
                raise UnsupportedSource("statement follows a syntactic terminal")
            self.visit(depth + 1)
            match statement:
                case Assign(targets, values) if type(statement) is Assign and type(targets) is tuple and type(values) is tuple:
                    if (not targets or len(targets) > slots or len(targets) != len(values) or any(not _index(slot, slots) for slot in targets)
                            or len(targets) != len(set(targets))):
                        raise UnsupportedSource("invalid parallel assignment")
                    for value in values:
                        self.need(value, slots, owner, depth + 2, "integer")
                case If(test, when_true, when_false) if type(statement) is If:
                    self.need(test, slots, owner, depth + 2, "boolean")
                    self.block(when_true, slots, owner, depth + 2, in_loop)
                    self.block(when_false, slots, owner, depth + 2, in_loop)
                case While(test, loop_body) if type(statement) is While:
                    if in_loop:
                        raise UnsupportedSource("nested while is outside this proof prototype")
                    self.need(test, slots, owner, depth + 2, "boolean")
                    _rank_slot(test)
                    self.block(loop_body, slots, owner, depth + 2, True)
                case ForRange(slot, count, loop_body) if type(statement) is ForRange:
                    if in_loop or not _index(slot, slots) or type(count) is not int or not 0 <= count <= MAX_RANGE:
                        raise UnsupportedSource("invalid bounded literal range or nested loop")
                    self.block(loop_body, slots, owner, depth + 2, True)
                case Return(expression) if type(statement) is Return and owner is not None:
                    self.need(expression, slots, owner, depth + 2, "integer")
                case Print(expression) if type(statement) is Print and owner is None:
                    self.need(expression, slots, owner, depth + 2, "integer")
                case Exit(expression) if type(statement) is Exit and owner is None:
                    self.need(expression, slots, owner, depth + 2, "integer")
                case _:
                    raise UnsupportedSource("invalid IR statement or disallowed effect")
            terminal = _terminal(statement)

    def check(self) -> None:
        if type(self.program) is not Program:
            raise UnsupportedSource("invalid program IR")
        _domain(self.program.domain)
        if type(self.program.functions) is not tuple or len(self.program.functions) > MAX_FUNCTIONS:
            raise UnsupportedSource("invalid function table")
        if type(self.program.entry_slots) is not int or not 0 <= self.program.entry_slots <= MAX_LOCALS:
            raise UnsupportedSource("invalid entry locals")
        for index, fn in enumerate(self.program.functions):
            if (type(fn) is not Function or type(fn.parameters) is not int or type(fn.slots) is not int
                    or not 0 <= fn.parameters <= fn.slots <= MAX_LOCALS):
                raise UnsupportedSource("invalid function signature")
            self.edges[index] = set()
        for index, fn in enumerate(self.program.functions):
            self.block(fn.body, fn.slots, index, 1)
        self.block(self.program.entry, self.program.entry_slots, None, 1)
        active, complete = set(), set()

        def visit(owner: int | None) -> None:
            if owner in active:
                raise UnsupportedSource("recursive call graph is unsupported")
            if owner in complete:
                return
            active.add(owner)
            for callee in self.edges[owner]:
                visit(callee)
            active.remove(owner)
            complete.add(owner)

        visit(None)
        if len(complete) != len(self.program.functions) + 1:
            raise UnsupportedSource("all defined functions must be reachable from entry")


@dataclass(frozen=True, slots=True)
class _Int:
    low: int
    high: int
    # When analyzing a single loop backedge: value <= old rank + delta.
    # None means no known relation. Never carry this across nested analysis.
    delta: int | None = None


@dataclass(frozen=True, slots=True)
class _Bool:
    can_false: bool
    can_true: bool


_Value = _Int | _Bool
_State = dict[int, _Int]


def _range(low: int, high: int, delta: int | None = None) -> _Int:
    if not I32_MIN <= low <= high <= I32_MAX:
        raise UnsupportedSource("integer intermediate outside signed i32")
    return _Int(low, high, delta)


def _require_int(value: _Value) -> _Int:
    if type(value) is not _Int:
        raise UnsupportedSource("expected integer, not boolean")
    return value


def _require_bool(value: _Value) -> _Bool:
    if type(value) is not _Bool:
        raise UnsupportedSource("condition requires boolean comparison")
    return value


def _join_int(a: _Int | None, b: _Int | None) -> _Int | None:
    if a is None:
        return b
    if b is None:
        return a
    delta = max(a.delta, b.delta) if a.delta is not None and b.delta is not None else None
    return _Int(min(a.low, b.low), max(a.high, b.high), delta)


def _join_state(a: _State | None, b: _State | None) -> _State | None:
    if a is None:
        return b
    if b is None:
        return a
    # Only definitely assigned variables survive a merge.
    return {slot: _join_int(a[slot], b[slot]) for slot in a.keys() & b.keys()}


def _clear_rank(state: _State) -> _State:
    return {slot: _Int(value.low, value.high) for slot, value in state.items()}


def _delta_min(*candidates: int | None) -> int | None:
    known = [number for number in candidates if number is not None]
    return min(known) if known else None


def _math(op: str, a: _Int, b: _Int) -> _Int:
    if op == "+":
        delta = _delta_min(None if a.delta is None else a.delta+b.high,
                           None if b.delta is None else b.delta+a.high)
        return _range(a.low+b.low, a.high+b.high, delta)
    if op == "-":
        return _range(a.low-b.high, a.high-b.low, None if a.delta is None else a.delta-b.low)
    if op == "*":
        bounds = [a.low*b.low, a.low*b.high, a.high*b.low, a.high*b.high]
        return _range(min(bounds), max(bounds))
    if a.low < 0 or b.low <= 0:
        raise UnsupportedSource("division/remainder requires nonnegative dividend and positive divisor")
    if op == "//":
        # For a>0, dividing by >=2 strictly decreases a.
        decrease = a.delta - 1 if a.delta is not None and a.low > 0 and b.low >= 2 else None
        return _range(a.low//b.high, a.high//b.low, _delta_min(a.delta, decrease))
    if op == "%":
        # Always 0 <= a%b < b when b>0; also a%b <= a for a>=0.
        delta = _delta_min(a.delta, None if b.delta is None else b.delta-1)
        return _range(0, min(a.high, b.high-1), delta)
    raise UnsupportedSource("invalid arithmetic operator")


def _compare(op: str, a: _Int, b: _Int) -> _Bool:
    if op in ("==", "!="):
        can_eq = a.low <= b.high and b.low <= a.high
        must_eq = a.low == a.high == b.low == b.high
        return _Bool(not must_eq, can_eq) if op == "==" else _Bool(can_eq, not must_eq)
    if op == "<":
        return _Bool(a.high >= b.low, a.low < b.high)
    if op == "<=":
        return _Bool(a.high > b.low, a.low <= b.high)
    return _compare(_REVERSE[op], b, a)


def _refine(state: _State, test: Expr, truth: bool, result: _Bool) -> _State | None:
    if not (result.can_true if truth else result.can_false):
        return None
    if type(test) is not Compare:
        return state.copy()
    op, left, right = test.op, test.left, test.right
    if not truth:
        op = _INVERSE[op]
    if type(left) is IntLiteral and type(right) is Ref:
        op, left, right = _REVERSE[op], right, left
    if type(left) is not Ref or type(right) is not IntLiteral:
        return state.copy()
    fact = state[left.slot]
    low, high, n = fact.low, fact.high, right.value
    match op:
        case "==": low, high = max(low,n), min(high,n)
        case "!=":
            if low == n: low += 1
            if high == n: high -= 1
        case "<": high = min(high,n-1)
        case "<=": high = min(high,n)
        case ">": low = max(low,n+1)
        case ">=": low = max(low,n)
    if low > high:
        return None
    refined = state.copy()
    refined[left.slot] = _Int(low, high, fact.delta)
    return refined


@dataclass(slots=True)
class _Flow:
    normal: _State | None
    returned: _Int | None = None
    steps: int = 0
    output: int = 0


class _Analysis:
    def __init__(self, program: Program):
        self.program = program
        self.visits = 0
        self.seen_calls: set[int] = set()

    def tick(self) -> None:
        self.visits += 1
        if self.visits > MAX_ANALYSIS_VISITS:
            raise UnsupportedSource("abstract analysis work budget exceeded")

    @staticmethod
    def bounded(steps: int, output: int) -> None:
        if steps > MAX_STEPS:
            raise UnsupportedSource("static execution work bound exceeds profile")
        if output > MAX_OUTPUT_BYTES:
            raise UnsupportedSource("static output bound exceeds profile")

    def expression(self, expr: Expr, state: _State) -> tuple[_Value,int]:
        self.tick()
        match expr:
            case IntLiteral(value): return _range(value,value),1
            case Ref(slot):
                if slot not in state:
                    raise UnsupportedSource("local is not definitely assigned")
                return state[slot],1
            case Arg(_): return _Int(0,self.program.domain.max_arg_value),1
            case Unary(op, operand):
                value,cost=self.expression(operand,state); a=_require_int(value)
                return (a if op=="+" else _range(-a.high,-a.low)),cost+1
            case Binary(op,left,right):
                a,cost_a=self.expression(left,state); b,cost_b=self.expression(right,state)
                return _math(op,_require_int(a),_require_int(b)),cost_a+cost_b+1
            case Compare(op,left,right):
                a,cost_a=self.expression(left,state); b,cost_b=self.expression(right,state)
                return _compare(op,_require_int(a),_require_int(b)),cost_a+cost_b+1
            case Call(function,args):
                self.seen_calls.add(function)
                evaluated=[self.expression(arg,state) for arg in args]
                values=[_require_int(value) for value,_ in evaluated]
                called=self.program.functions[function]
                # Relation to the caller's current while rank is not carried
                # through a call. This is conservative, not unsound aliasing.
                called_state={i:_Int(value.low,value.high) for i,value in enumerate(values)}
                result=self.block(called.body,called_state)
                if result.normal is not None or result.returned is None or result.output:
                    raise UnsupportedSource("pure function must return integer on every reachable path")
                cost=1+sum(cost for _,cost in evaluated)+result.steps
                self.bounded(cost,0)
                return _Int(result.returned.low,result.returned.high),cost
        raise UnsupportedSource("unknown checked expression")

    def loop_pass(self, statement: While, header: _State, rank: int) -> tuple[_State | None, _Flow | None, int]:
        """Split the guard and check the same strict rank on every live backedge."""
        value, test_cost = self.expression(statement.test, header)
        condition = _require_bool(value)
        on_true = _refine(header, statement.test, True, condition)
        false_exit = _refine(header, statement.test, False, condition)
        if on_true is None:
            return false_exit, None, test_cost
        current = on_true[rank]
        if current.low <= 0:
            raise UnsupportedSource("while guard does not prove a positive rank")
        ranked = _clear_rank(on_true)
        ranked[rank] = _Int(current.low, current.high, 0)
        body = self.block(statement.body, ranked)
        if body.normal is not None:
            end = body.normal[rank]
            strict_relation = end.delta is not None and end.delta <= -1
            if end.low < 0 or not (strict_relation or end.high < current.low):
                raise UnsupportedSource("while backedge cannot prove nonnegative strict progress")
            body.normal = _clear_rank(body.normal)
        if body.returned is not None:
            body.returned = _Int(body.returned.low, body.returned.high)
        return false_exit, body, test_cost

    def finite_while(self, statement: While, initial: _State, rank: int) -> _Flow:
        """Cover each possible iteration; succeed only when no live path remains.

        Unlike an invariant, this keeps changed locals separate from their
        original values. It handles short contracting loops generically without
        choosing special arithmetic, a source pattern or input examples.
        """
        active = initial
        result = _Flow(None, steps=1)  # The while statement itself.
        for _ in range(MAX_FIXPOINTS):
            false_exit, body, test_cost = self.loop_pass(statement, active, rank)
            result.normal = _join_state(result.normal, false_exit)
            result.steps += test_cost
            self.bounded(result.steps, result.output)
            if body is None:
                return result
            result.returned = _join_int(result.returned, body.returned)
            result.steps += body.steps
            result.output += body.output
            self.bounded(result.steps, result.output)
            if body.normal is None:
                return result
            active = body.normal
        raise UnsupportedSource("loop invariant or finite iteration proof exceeded analysis bound")

    def loop(self, statement: While, entry: _State) -> _Flow:
        rank = _rank_slot(statement.test)
        if rank not in entry or entry[rank].low < 0:
            raise UnsupportedSource("while rank must be definitely assigned and nonnegative")
        initial = _clear_rank(entry)
        header = initial
        bound = entry[rank].high
        previously_seen = self.seen_calls.copy()
        for _ in range(MAX_FIXPOINTS):
            false_exit, body, test_cost = self.loop_pass(statement, header, rank)
            if body is None:
                return _Flow(false_exit, None, test_cost + 1, 0)
            next_header = _join_state(initial, body.normal)
            if next_header == header:
                steps = 1 + (bound + 1) * test_cost + bound * body.steps
                output = bound * body.output
                self.bounded(steps, output)
                return _Flow(false_exit, body.returned, steps, output)
            header = next_header
        # The abandoned invariant may have visited calls not present in the
        # finite proof. Their speculative visits are not admission witnesses.
        self.seen_calls = previously_seen
        return self.finite_while(statement, initial, rank)

    def finite_range(self, statement: ForRange, state: _State) -> _Flow:
        # Exact finite iteration values preserve Python's loop-target overwrite,
        # zero-iteration behavior and the final assigned value after the loop.
        result = _Flow(state, steps=1)
        for index in range(statement.count):
            if result.normal is None:
                break
            iteration = result.normal.copy()
            iteration[statement.slot] = _Int(index, index)
            body = self.block(statement.body, iteration)
            result = _Flow(body.normal, _join_int(result.returned, body.returned),
                           result.steps + 1 + body.steps, result.output + body.output)
            self.bounded(result.steps, result.output)
        return result

    def statement(self, statement: Statement, state: _State) -> _Flow:
        self.tick()
        match statement:
            case Assign(targets,values):
                evaluated=[self.expression(value,state) for value in values]
                result=state.copy()
                for slot,(value,_) in zip(targets,evaluated,strict=True):
                    result[slot]=_require_int(value)
                return _Flow(result,None,1+sum(cost for _,cost in evaluated),0)
            case If(test,when_true,when_false):
                value,cost=self.expression(test,state); condition=_require_bool(value)
                true_state=_refine(state,test,True,condition); false_state=_refine(state,test,False,condition)
                a=self.block(when_true,true_state) if true_state is not None else _Flow(None)
                b=self.block(when_false,false_state) if false_state is not None else _Flow(None)
                return _Flow(_join_state(a.normal,b.normal),_join_int(a.returned,b.returned),
                             1+cost+max(a.steps,b.steps),max(a.output,b.output))
            case While(): return self.loop(statement,state)
            case ForRange(): return self.finite_range(statement,state)
            case Return(expr):
                value,cost=self.expression(expr,state)
                return _Flow(None,_require_int(value),cost+1,0)
            case Print(expr):
                value,cost=self.expression(expr,state); a=_require_int(value)
                return _Flow(state,None,cost+1,max(len(str(a.low)),len(str(a.high)))+1)
            case Exit(expr):
                value,cost=self.expression(expr,state); a=_require_int(value)
                if not 0 <= a.low <= a.high <= 125:
                    raise UnsupportedSource("exit status outside supported range")
                return _Flow(None,None,cost+1,0)
        raise UnsupportedSource("unknown checked statement")

    def block(self, body: Block, state: _State) -> _Flow:
        result=_Flow(state)
        for statement in body:
            if result.normal is None:
                # All syntax/effects have already been checked. Extra unreachable
                # statements are conservatively outside this prototype.
                raise UnsupportedSource("statement follows a guaranteed terminal")
            current=self.statement(statement,result.normal)
            result=_Flow(current.normal,_join_int(result.returned,current.returned),
                         result.steps+current.steps,result.output+current.output)
            self.bounded(result.steps,result.output)
        return result


def check_program(program: Program) -> Certificate:
    """Validate immutable IR without consulting a source AST or expected outputs."""
    _Shape(program).check()
    checker=_Analysis(program)
    outcome=checker.block(program.entry,{})
    if len(checker.seen_calls)!=len(program.functions):
        raise UnsupportedSource("all functions require a reachable checked call")
    if outcome.returned is not None:
        raise UnsupportedSource("entry cannot return a function value")
    return Certificate(outcome.steps,outcome.output)


def validate_argv(program: Program, argv: tuple[str,...]) -> tuple[int,...]:
    _domain(program.domain)
    if type(argv) is not tuple or len(argv)!=program.domain.arg_count:
        raise UnsupportedSource("argv count outside declared input domain")
    result=[]
    for arg in argv:
        if type(arg) is not str or not 1<=len(arg)<=4 or not all('0'<=c<='9' for c in arg):
            raise UnsupportedSource("argv must be 1–4 ASCII decimal digits")
        value=int(arg)
        if value>program.domain.max_arg_value:
            raise UnsupportedSource("argv value exceeds declared domain")
        result.append(value)
    return tuple(result)


class _Runtime:
    """Checked-plan reference only. Actual source/target must be compared separately."""

    def __init__(self,program:Program,args:tuple[int,...],certificate:Certificate):
        self.program=program; self.args=args; self.certificate=certificate
        self.remaining=certificate.max_steps; self.out=bytearray()

    def tick(self):
        self.remaining-=1
        if self.remaining<0:
            raise AssertionError("runtime exceeded proven bound")

    def expression(self,expr:Expr,state:dict[int,int]):
        self.tick()
        match expr:
            case IntLiteral(value): return value
            case Ref(slot): return state[slot]
            case Arg(index): return self.args[index]
            case Unary(op,operand):
                value=self.expression(operand,state); return value if op=="+" else -value
            case Binary(op,left,right):
                a=self.expression(left,state); b=self.expression(right,state)
                return {"+":operator.add,"-":operator.sub,"*":operator.mul,"//":operator.floordiv,"%":operator.mod}[op](a,b)
            case Compare(op,left,right):
                a=self.expression(left,state); b=self.expression(right,state); return _COMPARE_OP[op](a,b)
            case Call(index,args):
                values=[self.expression(arg,state) for arg in args]
                signal=self.block(self.program.functions[index].body,dict(enumerate(values)))
                assert signal is not None and signal[0]=="return"
                return signal[1]
        raise AssertionError("invalid checked expression")

    def block(self,body:Block,state:dict[int,int]):
        for statement in body:
            self.tick()
            match statement:
                case Assign(targets,values):
                    evaluated=[self.expression(value,state) for value in values]
                    state.update(zip(targets,evaluated,strict=True))
                case If(test,a,b):
                    signal=self.block(a if self.expression(test,state) else b,state)
                    if signal is not None: return signal
                case While(test,loop_body):
                    while self.expression(test,state):
                        signal=self.block(loop_body,state)
                        if signal is not None: return signal
                case ForRange(slot,count,loop_body):
                    for index in range(count):
                        self.tick()
                        state[slot]=index
                        signal=self.block(loop_body,state)
                        if signal is not None: return signal
                case Return(expr): return "return",self.expression(expr,state)
                case Print(expr):
                    self.out.extend(f'{self.expression(expr,state)}\n'.encode('ascii'))
                    if len(self.out)>self.certificate.max_output_bytes:
                        raise AssertionError("runtime exceeded proven output bound")
                case Exit(expr): return "exit",self.expression(expr,state)
        return None


def predict(program:Program,argv:tuple[str,...])->tuple[bytes,bytes,int]:
    certificate=check_program(program)
    runtime=_Runtime(program,validate_argv(program,argv),certificate)
    result=runtime.block(program.entry,{})
    assert result is None or result[0]=="exit"
    return bytes(runtime.out),b"",0 if result is None else result[1]
