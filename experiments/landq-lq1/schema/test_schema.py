"""Static schema contracts. The captured projects are parsed, never imported."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from extract import canonical_bytes, extract_schema

FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures'
ROOT = 'src/pkg/'
ONE = 'src/example.py'


def one(code):
    return extract_schema({ONE: code.encode('utf8')})


class SchemaTests(unittest.TestCase):
    def test_imports_tuples_option_alias_and_raw_spans(self):
        main = '''"""ñ😊"""
from dataclasses import dataclass as rec
from collections.abc import Mapping
from .kinds import Mode
@rec(frozen=True)
class Entry:
    mode: Mode
    tags: frozenset[str]
    pair: tuple[bool, int]
    counts: Mapping[str, tuple[int, ...]]
    note: str | None = None
    along: tuple[int, ...] = (1, -2)
Item = Entry | Mode
'''
        kinds = 'from enum import Enum as E\nclass Mode(E):\n    RUN = "run"\n    PAUSE = "pause"\n'
        files = {ROOT+'__init__.py':b'',ROOT+'kinds.py':kinds.encode(),ROOT+'data.py':main.encode()}
        m = extract_schema(files)
        self.assertEqual(m['diagnostics'], [])
        self.assertEqual(canonical_bytes(m), canonical_bytes(extract_schema(dict(reversed(list(files.items()))))))
        self.assertFalse(m['runtime_verified'])
        entry = m['definitions']['pkg.data.Entry']
        self.assertEqual([f['name'] for f in entry['fields']], ['mode','tags','pair','counts','note','along'])
        self.assertEqual(entry['fields'][0]['type'], {'kind':'ref','name':'pkg.kinds.Mode'})
        self.assertEqual(entry['fields'][1]['type'], {'kind':'frozenset','item':{'kind':'str'}})
        self.assertEqual(entry['fields'][2]['type'], {'kind':'tuple-fixed','items':[{'kind':'bool'},{'kind':'int'}]})
        self.assertEqual(entry['fields'][3]['type'], {'kind':'mapping','key':{'kind':'str'},'value':{'kind':'tuple','item':{'kind':'int'}}})
        self.assertEqual(entry['fields'][4]['default'], {'kind':'none','value':None})
        self.assertEqual(entry['fields'][5]['default']['value'][1], {'kind':'int','value':-2})
        self.assertEqual(m['definitions']['pkg.data.Item']['target']['kind'], 'union')
        self.assertEqual([x['value']['value'] for x in m['definitions']['pkg.kinds.Mode']['members']], ['run','pause'])
        span = entry['span']; raw = main.encode()[span['start']:span['end']]
        self.assertTrue(raw.startswith(b'@rec(')); self.assertTrue(raw.endswith(b'(1, -2)'))
        self.assertEqual(hashlib.sha256(raw).hexdigest(),span['sha256'])

    def test_readonly_and_unsupported(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp)/'must-not-exist'
            m = one(f'''from dataclasses import dataclass
@dataclass(frozen=True)
class Bad:
    danger: str = open({str(marker)!r},'w').write('owned')
''')
            self.assertFalse(marker.exists())
            self.assertNotIn('example.Bad', m['definitions'])
            self.assertTrue(m['diagnostics'])

    def test_adversarial(self):
        header='from dataclasses import dataclass\n'
        bads = {
            'class code':header+'@dataclass(frozen=True)\nclass X:\n x: int\n print(1)',
            'decorator':header+'@dataclass(frozen=bool(1))\nclass X: pass',
            'field duplicate':header+'@dataclass(frozen=True)\nclass X:\n x:int\n x:str',
            'unknown builtin':header+'@dataclass(frozen=True)\nclass X:\n x: complex',
            'shadow builtin':'int = str\n'+header+'@dataclass(frozen=True)\nclass X:\n x: int',
            'default type':header+'@dataclass(frozen=True)\nclass X:\n x: bool = 1',
            'enum aliases':'from enum import Enum\nclass X(Enum):\n A=1\n B=1',
            'method with effects':header+'@dataclass(frozen=True)\nclass X:\n x: int\n @danger()\n def __post_init__(self): pass',
            'subclass':header+'@dataclass(frozen=True)\nclass X(tuple):\n x: int',
            'builtin alias':'X = int()',
            'out of package':'from ..other import Missing\nX = Missing | int',
            'unresolved':header+'@dataclass(frozen=True)\nclass X:\n x: Missing',
            'member rewriting':'from enum import Enum\nclass X(Enum):\n _ignore_="A"\n A="a"',
            'unsup ref':header+'@dataclass()\nclass Before: pass\nX = Before | int',
            'future ref':'X = Later | int\n'+header+'@dataclass(frozen=True)\nclass Later: pass',
            'conditional':'if True:\n X = int',
            'assignment':'x=print(1)\nX = x|int',
        }
        for desc,code in bads.items():
            with self.subTest(desc=desc):
                m=one(code)
                self.assertNotIn('example.X', m['definitions'])
                self.assertTrue(m['diagnostics'])
                self.assertFalse(m['runtime_verified'])

    def test_syntax_path_encoding_and_collision(self):
        for files in ({'../a.py':b''},{'src/q.py':b'\xff'}, {'src/q.py':b'a('},
                      {'src/p.py':b'', 'src/p/__init__.py':b''}):
            with self.subTest(files=list(files)):
                with self.assertRaises(ValueError):
                    extract_schema(files)

    def test_quarantine_dynamic_initializers_and_stdlib_shadow(self):
        head='from dataclasses import dataclass\n'
        rec='@dataclass(frozen=True)\nclass X:\n x: int\n'
        for hazard in [
            'globals()["dataclass"] = evil',
            'setattr(__import__("builtins"), "int", evil)',
            'def f(x=mutate()): pass',
            '@mutate()\ndef f(): pass',
            'class Bad(type):\n run()',
            'from external import names',
            'if True:\n int=str',
        ]:
            with self.subTest(hazard=hazard):
                for code in (head+hazard+'\n'+rec,head+rec+hazard+'\n'):
                    m=one(code)
                    self.assertNotIn('example.X',m['definitions'])
                    self.assertTrue(any(x['code']=='unsafe-initializer' for x in m['diagnostics']))
        with self.assertRaises(ValueError):
            extract_schema({'src/dataclasses.py':b'def dataclass(**opts): return dangerous()',
                            ONE:(head+rec).encode()})
        source={ROOT+'__init__.py':b'',ROOT+'dep.py':(head+rec+'globals().clear()').encode(),
                ROOT+'consumer.py':b'from .dep import X\nY = X | int'}
        self.assertNotIn('pkg.consumer.Y',extract_schema(source)['definitions'])
        source[ROOT+'consumer.py'] = b'from .dep import X\nfrom dataclasses import dataclass\n@dataclass(frozen=True)\nclass CleanLooking:\n n:int'
        self.assertNotIn('pkg.consumer.CleanLooking',extract_schema(source)['definitions'])
        source[ROOT+'__init__.py']=b'globals().clear()'
        source[ROOT+'dep.py']=(head+rec).encode()
        self.assertNotIn('pkg.dep.X',extract_schema(source)['definitions'])

    def test_unrelated_layout_never_survives_unproved_eager_type_expression(self):
        head = 'from dataclasses import dataclass\n'
        rec = '@dataclass(frozen=True)\nclass SafeLooking:\n ok:bool\n'
        shared = {ROOT+'__init__.py':b'',ROOT+'source.py':b'def f(): return None'}
        imported_f = head+'from .source import f\nA = f | None\n'+rec
        class_local = (head + '@dataclass(frozen=True)\nclass A: pass\n'
                       + '@dataclass(frozen=True)\nclass B:\n A:int=0\n b:A|None=None\n' + rec)
        for sample in (imported_f, class_local):
            with self.subTest(sample=sample):
                files = {**shared, ROOT+'bad.py':sample.encode(),
                         ROOT+'consumer.py':('from .bad import SafeLooking\n'+head+
                         '@dataclass(frozen=True)\nclass AlsoSafeLooking: pass').encode()}
                m=extract_schema(files)
                self.assertNotIn('pkg.bad.SafeLooking',m['definitions'])
                self.assertNotIn('pkg.consumer.AlsoSafeLooking',m['definitions'])
                self.assertTrue(any(x['code']=='unsafe-initializer' for x in m['diagnostics']))

    def test_full_real_layout_names_fields_and_inventory(self):
        root=FIXTURES/'upstream'
        sources={p.relative_to(root).as_posix():p.read_bytes() for p in (root/'src').rglob('*.py')}
        m=extract_schema(sources)
        models={
            'Change':'number head branch base fork first files','Lane':'name paths risk seconds',
            'PreCheck':'head green behind','Queued':'change pre red_before owned',
            'BatchPolicy':'base_risk red_penalty target_pass max_size stale_commits',
            'WindowPolicy':'minimum maximum grow','SettlePolicy':'max_infra_retries',
            'FlakePolicy':'max_failed rerun_prefixes'}
        settle={'BatchResult':'members green infra failed_tests named_files',
                'QueueFacts':'main pre_red lone_failures infra_retries','Land':'members',
                'Retry':'','HaltForInfra':'','WaitForMain':'','DropPreRed':'dropped kept',
                'SuspectMain':'test changes','CheckMain':'','Pause':'number','Reject':'number','Split':'ordered half'}
        bisect={'LandHalf':'first','JudgeFirstHalf':''}
        expected={f'landq.core.{mod}.{n}':v.split() for mod,ds in
                  [('bisect',bisect),('settle',settle),('model',models)] for n,v in ds.items()}
        actual={k:[f['name'] for f in d['fields']] for k,d in m['definitions'].items() if d['kind']=='record'}
        self.assertEqual(actual,expected)
        deferred_functions={'require_probability','named_files','blame_split','main_suspect','red_action',
                            'single_red_action','decide','window_after','halves_outcome','keep_other_verdict'}
        self.assertEqual({d['scope'].split('.')[-1] for d in m['diagnostics'] if d['code']=='function-deferred'},
                         deferred_functions)
        self.assertEqual({d['scope'] for d in m['diagnostics'] if d['code']=='unsupported'},
                         {'landq.core.model.PolicyError','landq.core.model.BlamePattern'})
        self.assertEqual([(mod['name'],len(mod['statements'])) for mod in m['modules']],
            [('landq',1),('landq.core',1),('landq.core.bisect',7),('landq.core.model',16),('landq.core.settle',24)])

    def test_actual_five_files(self):
        provenance = json.loads((FIXTURES/'provenance.json').read_text())
        self.assertEqual(provenance['commit'], '50a1921b5702da0e5eadf7767ff9c0642e196942')
        files={}
        for f in provenance['files']:
            if f['path'].startswith('src/'):
                raw=(FIXTURES/'upstream'/f['path']).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), f['sha256'])
                files[f['path']]=raw
        self.assertEqual((len(files),sum(map(len,files.values()))),(5,13829))
        m=extract_schema(files); defs=m['definitions']
        self.assertEqual([f['name'] for f in defs['landq.core.model.Change']['fields']], ['number','head','branch','base','fork','first','files'])
        self.assertEqual([x['value']['value'] for x in defs['landq.core.model.MainHealth']['members']], ['green','red','unknown'])
        self.assertEqual([d['name'].rsplit('.',1)[1] for d in defs['landq.core.settle.Action']['target']['items']],
                         ['Land','Retry','HaltForInfra','WaitForMain','DropPreRed','SuspectMain','CheckMain','Pause','Reject','Split'])
        self.assertEqual(len(defs['landq.core.bisect.HalvesOutcome']['target']['items']),2)
        self.assertEqual(defs['landq.core.model.SettlePolicy']['deferred_methods'],['__post_init__'])
        self.assertNotIn('landq.core.model.BlamePattern',defs)
        self.assertNotIn('landq.core.model.PolicyError',defs)
        self.assertFalse(m['runtime_verified'])
        for d in m['diagnostics']:
            self.assertIn(d['path'],files); span=d['span']
            self.assertEqual(hashlib.sha256(files[d['path']][span['start']:span['end']]).hexdigest(),span['sha256'])
        for d in defs.values():
            raw=files[d['path']]
            for thing in [d, *d.get('fields',[]), *d.get('members',[])]:
                s=thing['span']; self.assertEqual(hashlib.sha256(raw[s['start']:s['end']]).hexdigest(),s['sha256'])

if __name__ == '__main__':
    unittest.main()
