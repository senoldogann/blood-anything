"""Tiny authored metadata fixture, independent expected graph in test_planner."""
import json, hashlib

def enc(v):return (json.dumps(v,sort_keys=True,separators=(",",":"))+"\n").encode()
def gb(b):return hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()
def reseal(old,files):
    d=json.loads(old)
    d["files"]=[{"path":p,"git_sha1":gb(b),"size":len(b)} for p,b in sorted(files.items())]
    return enc(d)

def fixture(*,wrong_link=False,extra_importer=False,missing_snapshot=False,unsafe_glob=False,override_catalog=False,override_literal=False,separate_lock=False,missing_boot_snapshot=False,selector_override=False):
    files={
        "package.json":enc({"name":"root","private":True,"packageManager":"pnpm@12.26.0","devDependencies":{"a":"workspace:*"},"scripts":{"build":"node build.js"}}),
        "packages/a/package.json":enc({"name":"a","version":"1.0.0","dependencies":{"alias":"workspace:b@*","dep":"catalog:","local":"file:./vendor"},"exports":{".":"./index.js","./utils":{"node":"./node.js","default":"./browser.js"}}}),
        "packages/b/package.json":enc({"name":"b","version":"2.0.0","dependencies":{"renamed":"npm:leaf@2.0.0"},"peerDependencies":{"peer":"^1.0.0"}}),
        "packages/excluded/package.json":enc({"name":"excluded"}),
        "pnpm-workspace.yaml":b"packages:\n  - "+(b"packages/{a,b}" if unsafe_glob else b"packages/*")+b"\n  - '!packages/excluded'\ncatalog:\n  dep: 1.2.3\npatchedDependencies:\n  leaf@2.0.0: patches/leaf.patch\n",
    }
    files["pnpm-lock.yaml"]=f"""---
lockfileVersion: '9.0'
importers:
  .:
    configDependencies: {{}}
    packageManagerDependencies:
      pnpm: {{specifier: 12.26.0, version: 12.26.0}}
packages:
  pnpm@12.26.0: {{resolution: {{integrity: sha512-demo}}}}
snapshots:
  pnpm@12.26.0: {{}}
---
lockfileVersion: '9.0'
pnpmfileChecksum: authored-fixture-checksum
catalogs:
  default:
    dep: {{specifier: 1.2.3, version: 1.2.3}}
patchedDependencies:
  leaf@2.0.0: deadbeef
importers:
  .:
    devDependencies:
      a: {{specifier: 'workspace:*', version: 'link:packages/a'}}
  packages/a:
    dependencies:
      alias: {{specifier: 'workspace:b@*', version: 'link:../{"excluded" if wrong_link else "b"}'}}
      dep: {{specifier: 1.2.3, version: 1.2.3}}
      local: {{specifier: 'file:./vendor', version: 'file:packages/a/vendor'}}
  packages/b:
    dependencies:
      renamed: {{specifier: 'npm:leaf@2.0.0', version: 'leaf@2.0.0'}}
{"  extra: {}" if extra_importer else ""}
packages:
  dep@1.2.3: {{resolution: {{integrity: sha512-authored}}}}
  leaf@2.0.0: {{resolution: {{integrity: sha512-leaf}}}}
snapshots:
  dep@1.2.3:
    dependencies:
      leaf: 2.0.0
{'  leaf@2.0.0: {}' if not missing_snapshot else ''}
""".encode()
    if override_catalog or override_literal:
        files["pnpm-workspace.yaml"]+=b"overrides:\n  dep: "+(b"1.2.3" if override_literal else b"'catalog:'")+b"\n"
        files["pnpm-lock.yaml"]=files["pnpm-lock.yaml"].replace(b"catalogs:\n  default:\n    dep: {specifier: 1.2.3, version: 1.2.3}\n",b"overrides:\n  dep: 1.2.3\n")
    if selector_override:
        files["pnpm-workspace.yaml"]+=b"overrides:\n  dep@^1: 'catalog:'\n"
        files["pnpm-lock.yaml"]=files["pnpm-lock.yaml"].replace(b"catalogs:\n  default:\n    dep: {specifier: 1.2.3, version: 1.2.3}\n",b"overrides:\n  dep@^1: 1.2.3\n")
    if separate_lock:files["pnpm-workspace.yaml"]+=b"sharedWorkspaceLockfile: false\n"
    if missing_boot_snapshot:
        files["pnpm-lock.yaml"]=files["pnpm-lock.yaml"].replace(b"  pnpm@12.26.0: {}\n",b"  other@1.2.3: {}\n")
    origin=enc({"schema":"pnpm-reviewed-metadata-input-v1","repo":"example/fixture","commit":"a"*40,"tree":"b"*40,"files":[],"capture_scope":"reviewed-manifest-path-inventory","excluded_prefixes":[],"configuration_paths":[],"license":"authored"})
    return reseal(origin,files),files
