"""Data-only independent preflight of exact pinned upstream CLI and expected rows.

This test never executes the source, imports it, or runs the native compiler.
"""

import ast
import hashlib
from itertools import product
import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "benchmarks" / "pylint-exit"
SOURCE = BENCH / "pylint_exit.py"
SOURCE_SHA = "0ca1cbd0fd287a5cc93f425835f02e70e2dd10c2d3a200e96f8d9986587e8d71"
LICENSE_SHA = "8180820a55420f040fa2524461cc9f7b816f23683514b808e08c0f50dfd8d487"
GOLD_SHA = {
    "cli-canonical-1024.jsonl":"2baf3509568da590f9b7e49419efe148cb2c52d41baa06b3de728045ecf96853",
    "cli-extra-18.jsonl":"aa28fdf3b5fd2e133a158640a22e8558f722325bcc64997edb4f6b8c97693d61",
}
# AST-visible physical declarations from the exact licensed source. Whole-file
# hash additionally binds comments, shebang, whitespace and every other byte.
INVENTORY = (
    ("ImportFrom", "__future__.print_function", 2, 2, "d3d300165ac60edb56f290ba406064bd864860fd3266e0ab0a310c8e7f5dfc05"),
    ("Import", "argparse", 4, 4, "f534a72c58d199602723840a24761409f227f4238759b1f6b1982afb8956b460"),
    ("Import", "sys", 5, 5, "9e77b3746ea081eb4c557e71cc84ca29dc66a89d18a07e85dba66a336e7310ae"),
    ("Assign", "version,__version__", 8, 8, "677a18ea3bcc67b174f8bd693d4c7ed55627410707127ade33cd10771472afee"),
    ("Assign", "__title__", 9, 9, "3850b44cf67fcfb1eb1abdafea8c3ce8a8a12786f63b1b270312908f9787fe9a"),
    ("Assign", "__summary__", 10, 10, "2057eaf8ab61580fb58b13edc39464f33dd4e33d9d149852df88c7e3ad8bb6f1"),
    ("Assign", "__uri__", 11, 11, "8974a68cce56f0212757d572bc1b79f29108e83d6b197d16e0f2c43ee26a11f2"),
    ("Assign", "exit_code_list", 15, 22, "6257df2d2cf2240839b7be46af4aa5c93fa8487a6ebd639d49b74ef6ec71218c"),
    ("FunctionDef", "decode", 25, 43, "8376caca3d848b00824b48c6d1ede078ab34e0e1d94a4c2c5fca40c8c383c920"),
    ("FunctionDef", "get_messages", 46, 64, "0b04d0da454a7d209bb285783796452f5e5817e81580cc4cf0720746899e296e"),
    ("FunctionDef", "get_exit_code", 67, 91, "6e4f865250fb9bc4dadb9737d5ad8778d702557af4e1d03132f3349430e288d6"),
    ("FunctionDef", "show_workings", 94, 107, "5e2ec8c8922fdcc60be79bb19c2a26be8c7f506a134bc9c400de590c36753a90"),
    ("FunctionDef", "handle_exit_code", 110, 158, "de2ec9a6018a84dc859d3d0ffb22a0169b7dfdca3d030b8b76e2bfc9879e8fef"),
    ("FunctionDef", "test", 161, 164, "8352b34987597c996448fca352851b8ae370671c30ddee7b2e1a73880f62bebc"),
    ("FunctionDef", "parse_args", 167, 186, "72940bfa6d4416fd716a9027ee968dbbd66427a9bac05f6de6af67bca2b7d6d1"),
    ("FunctionDef", "apply_enforcement_setting", 189, 225, "38473c0afc7c5be7bdffa0fb8804afed64ede47db66672f2e1f8d186650fbfb7"),
    ("FunctionDef", "handle_cli_flags", 228, 282, "ff6e5b5d3b243a3d1ba55ab482003911990bb6258e2f97a61a573bd3a6c229ee"),
    ("FunctionDef", "main", 285, 289, "4e50111c2074556491da4ec5adbc2dc4fb8d814b26568ecacb188f4f242fd8d8"),
    ("If", "guard", 292, 293, "00a517e255da161aa6eb4d1d8a0258ce40de4966263c2aedcb2dbe65e6805b4e"),
)
LABELS = ("fatal message issued", "error message issued", "warning message issued",
          "refactor message issued", "convention message issued", "usage error")
FLAGS = ((2,"-efail","--error-fail"),(4,"-wfail","--warn-fail"),
         (8,"-rfail","--refactor-fail"),(16,"-cfail","--convention-fail"))
ALIASES = {alias:bit for bit,*aliases in FLAGS for alias in aliases}
REACHABLE_CALLS = {
    "decode":{"format","int","zip"},
    "get_messages":{"decode"},
    "get_exit_code":{"decode","max"},
    "handle_exit_code":{"get_messages","get_exit_code","print"},
    "parse_args":{"argparse.ArgumentParser","parser.add_argument","parser.parse_args"},
    "apply_enforcement_setting":set(),
    "handle_cli_flags":{"apply_enforcement_setting"},
    "main":{"parse_args","handle_cli_flags","handle_exit_code","sys.exit"},
}
SEED_ARGV = ( ("0",), ("2",), ("-efail","2"),
              ("-cfail","-rfail","-wfail","-efail","63") )


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def node_name(node):
    if type(node) is ast.ImportFrom:
        return node.module+"."+node.names[0].name
    if type(node) is ast.Import:
        return node.names[0].name
    if type(node) is ast.Assign:
        return ",".join(target.id for target in node.targets)
    if type(node) is ast.FunctionDef:
        return node.name
    if type(node) is ast.If:
        return "guard"
    raise AssertionError(f"unexpected module node {type(node).__name__}")


def verify_pinned_source(raw, license_raw):
    """Independent exact preflight: validate every top-level declaration first."""
    require(len(raw)==7449 and sha(raw)==SOURCE_SHA,"full pinned source hash changed")
    require(sha(license_raw)==LICENSE_SHA,"upstream license hash changed")
    text=raw.decode("ascii")
    module=ast.parse(text)
    actual=[]
    for node in module.body:
        segment=ast.get_source_segment(text,node).encode("ascii")
        actual.append((type(node).__name__,node_name(node),node.lineno,node.end_lineno,sha(segment)))
    require(tuple(actual)==INVENTORY,"exact initializer/definition/guard spans changed")
    imports=module.body[:3]
    require(type(imports[0]) is ast.ImportFrom and imports[0].level==0
            and all(len(n.names)==1 and n.names[0].asname is None for n in imports),
            "module imports outside the exact ordinary initializer")
    for node in module.body[3:7]:
        require(type(node) is ast.Assign and type(node.value) is ast.Constant and type(node.value.value) is str,
                "module metadata initialization must be inert strings")
    table=ast.literal_eval(module.body[7].value)
    require(table==[(1<<i,label,int(i in {0,5})) for i,label in enumerate(LABELS)],
            "initial bit table differs from independently declared oracle")
    functions={n.name:n for n in module.body if type(n) is ast.FunctionDef}
    for name,node in functions.items():
        args=node.args
        require(not (args.defaults or args.kw_defaults or args.vararg or args.kwarg or args.kwonlyargs
                     or args.posonlyargs or node.decorator_list or node.returns or node.type_comment
                     or getattr(node,"type_params",())) and all(a.annotation is None for a in args.args),
                f"definition-time effects or unsupported form: {name}")
    guard=module.body[-1]
    require(ast.dump(guard,include_attributes=False)==ast.dump(ast.parse(
        'if __name__ == "__main__":\n    main()').body[0],include_attributes=False),
        "main guard changed")
    visited=set()
    def visit(name):
        if name in visited:
            return
        visited.add(name)
        fn=functions[name]
        require(not any(type(n) in (ast.Import,ast.ImportFrom) for n in ast.walk(fn)),
                f"reachable function imports another module: {name}")
        calls={ast.unparse(c.func) for c in ast.walk(fn) if type(c) is ast.Call}
        require(calls==REACHABLE_CALLS[name],f"reachable call graph changed: {name}")
        for callee in calls.intersection(functions):
            visit(callee)
    visit("main")
    require(visited==set(REACHABLE_CALLS),"reachable CLI closure changed")
    require(set(functions)-visited=={"show_workings","test"},"unreachable declaration inventory changed")
    printed=[]
    for call in ast.walk(functions["handle_exit_code"]):
        if type(call) is ast.Call and type(call.func) is ast.Name and call.func.id=="print":
            require(len(call.args)==1 and not call.keywords,"print arity changed")
            value=call.args[0]
            if type(value) is ast.BinOp and type(value.op) is ast.Mod:
                value=value.left
            require(type(value) is ast.Constant and type(value.value) is str,"print literal changed")
            printed.append(value.value)
    require(sorted(printed)==sorted(["The following messages were raised:","","  - %s", "",
                "Fatal messages detected.  Failing...","No fatal messages detected.  Exiting gracefully..."]),
            "space-sensitive output literals changed")
    return visited


def independent_result(argv):
    """Set-of-bit-weights oracle, not the upstream format/reverse/zip pipeline."""
    require(type(argv) is list and 1<=len(argv)<=16,"unexpected argv length")
    positions=[]
    enabled=set()
    for token in argv:
        if token in ALIASES:
            enabled.add(ALIASES[token])
        else:
            require(1<=len(token)<=4 and all("0"<=c<="9" for c in token),"non-admitted token")
            positions.append(int(token))
    require(len(positions)==1 and 0<=positions[0]<=63,"outside independently declared integer domain")
    mask=positions[0]
    chosen=[(weight,label) for weight,label in zip((1,2,4,8,16,32),LABELS,strict=True) if mask & weight]
    status=int(bool({weight for weight,_ in chosen}.intersection(enabled|{1,32})))
    lines=[]
    if chosen:
        lines=["The following messages were raised:","",*["  - "+label for _,label in chosen],""]
    lines += ["Fatal messages detected.  Failing..." if status else "No fatal messages detected.  Exiting gracefully..."]
    return ("\n".join(lines)+"\n","",status),mask,tuple(sorted(enabled))


def load_gold():
    cases=[]
    for filename,digest in GOLD_SHA.items():
        raw=(BENCH/filename).read_bytes()
        require(sha(raw)==digest,f"independent frozen oracle hash changed: {filename}")
        rows=[json.loads(line) for line in raw.splitlines()]
        require(len(rows)==(1024 if "canonical" in filename else 18),"gold cardinality changed")
        for row in rows:
            require(set(row)=={"id","argv","stdout","stderr","exit_code"},"gold row schema changed")
            expected,mask,enabled=independent_result(row["argv"])
            require(expected==(row["stdout"],row["stderr"],row["exit_code"]),f"independent gold mismatch: {row['id']}")
            if "canonical" in filename:
                aliases=[long for bit,_,long in FLAGS if bit in enabled]
                require(row["argv"]==aliases+[str(mask)] and row["id"]==f"flags-{sum(enabled):02d}-mask-{mask:02d}",
                        "canonical flag-mask coverage changed")
        cases.extend(rows)
    require(len({tuple(row["argv"]) for row in cases})==1042 and len({row["id"] for row in cases})==1042,"duplicate gold states")
    observed={(independent_result(row["argv"])[1],independent_result(row["argv"])[2]) for row in cases[:1024]}
    expected={(mask,tuple(bit for (bit,*_),on in zip(FLAGS,flags,strict=True) if on))
              for mask,flags in product(range(64),product((False,True),repeat=4))}
    require(observed==expected,"canonical 64 masks × 16 subsets not exhausted")
    require(sum(row["exit_code"] for row in cases[:1024])==943,"canonical expected statuses changed")
    require(sum(row["exit_code"] for row in cases[1024:])==15,"extra alias expected statuses changed")
    require(all(sum(tuple(row["argv"])==key for row in cases)==1 for key in SEED_ARGV),"seed coverage changed")
    return cases


class PylintExitCliStaticTests(unittest.TestCase):
    def test_exact_pinned_initializer_reachable_cli_and_frozen_gold(self):
        self.assertEqual(verify_pinned_source(SOURCE.read_bytes(),(BENCH/"LICENSE").read_bytes()),set(REACHABLE_CALLS))
        self.assertEqual(len(load_gold()),1042)
