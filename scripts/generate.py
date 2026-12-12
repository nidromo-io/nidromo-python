"""Generates src/nidromo/types.py and src/nidromo/_api.py from openapi/nidromo.openapi.json.

    python scripts/generate.py                 regenerate from the copy of the spec in openapi/
    python scripts/generate.py --update-spec   download the current public spec first (without its example values)
    python scripts/generate.py --check         fail when the generated files are not up to date (used in CI)

Only operations that work with an API key or without one are generated; account, billing and other management paths
(they need an account session in the console) are left out. Needs nothing but the standard library.
"""
from __future__ import annotations

import json
import keyword
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
SPEC_FILE = ROOT / "openapi" / "nidromo.openapi.json"
TYPES_FILE = ROOT / "src" / "nidromo" / "types.py"
API_FILE = ROOT / "src" / "nidromo" / "_api.py"
SPEC_URL = "https://nidromo.io/docs/nidromo.openapi.json"

EXCLUDED_PREFIXES = ["/v1/account", "/v1/billing", "/v1/keys", "/v1/calendar-links", "/v1/webhooks", "/v1/ticker", "/v1/site"]
METHODS = ["get", "post", "put", "patch", "delete"]
Schema = Dict[str, Any]


def one_line(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def ref_name(ref: str) -> str:
    return ref.replace("#/components/schemas/", "")


def pascal(s: str) -> str:
    return "".join(w[0].upper() + w[1:] for w in re.split(r"[^A-Za-z0-9]+", s) if w)


def snake(s: str) -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s)
    return re.sub(r"[^A-Za-z0-9]+", "_", s).lower()


def py_ident(s: str) -> str:
    n = snake(s)
    return n + "_" if keyword.iskeyword(n) or n in ("self", "body") else n


def doc_text(s: str) -> str:
    """Text inside a triple-quoted docstring."""
    return s.replace("\\", "\\\\").replace('"', '\\"')


def resolve_param(spec: Schema, p: Schema) -> Schema:
    if "$ref" in p:
        return spec.get("components", {}).get("parameters", {}).get(p["$ref"].replace("#/components/parameters/", ""), {})
    return p


def operations(spec: Schema) -> List[Schema]:
    out: List[Schema] = []
    seen = set()
    for path, item in spec["paths"].items():
        if any(path == p or path.startswith(p + "/") for p in EXCLUDED_PREFIXES):
            continue
        for method, op in item.items():
            if method not in METHODS or op.get("x-internal"):
                continue
            if any("accountSession" in s for s in op.get("security") or []):
                continue
            params = [resolve_param(spec, p) for p in op.get("parameters") or []]
            params = [p for p in params if p.get("name") and p.get("in") in ("path", "query")]

            def mk(p: Schema) -> Schema:
                return {"name": p["name"], "in": p["in"], "required": p["in"] == "path" or p.get("required") is True,
                        "description": one_line(p.get("description")), "schema": p.get("schema") or {"type": "string"},
                        "py": py_ident(p["name"])}

            path_names = re.findall(r"\{([^}]+)\}", path)
            path_params = [mk(next((p for p in params if p["in"] == "path" and p["name"] == n), {"name": n, "in": "path"}))
                           for n in path_names]
            query_params = [mk(p) for p in params if p["in"] == "query"]
            name = op.get("operationId") or method + pascal(path)
            if name in seen:
                name += pascal(method)
            seen.add(name)
            ok_status = sorted(s for s in (op.get("responses") or {}) if re.fullmatch(r"2\d\d", s))
            ok = ((op.get("responses") or {}).get(ok_status[0]) or {}).get("content") or {} if ok_status else {}
            types = list(ok)
            if "application/json" in types or not types:
                result = "json"
            elif any(t.startswith("text/") and t != "text/event-stream" for t in types):
                result = "text"
            else:
                result = "response"
            ref = ((ok.get("application/json") or {}).get("schema") or {}).get("$ref")
            events = [ref_name(s["$ref"]) for s in ((ok.get("text/event-stream") or {}).get("x-sse-events") or {}).values() if "$ref" in s]
            body = (((op.get("requestBody") or {}).get("content") or {}).get("application/json") or {}).get("schema")
            out.append({
                "name": name, "py": snake(name), "method": method.upper(), "path": path,
                "summary": one_line(op.get("summary")), "description": one_line(op.get("description")),
                "path_params": path_params, "query_params": query_params,
                "body": {"schema": body, "required": (op.get("requestBody") or {}).get("required") is True} if body else None,
                "result": result, "response_type": ref_name(ref) if ref else None, "events": events,
            })
    return out


def used_schemas(spec: Schema, ops: List[Schema]) -> List[str]:
    all_schemas = spec.get("components", {}).get("schemas", {})
    out: List[str] = []

    def refs(node: Any) -> List[str]:
        found: List[str] = []
        if isinstance(node, dict):
            for k, v in node.items():
                if k == "$ref" and isinstance(v, str):
                    found.append(ref_name(v))
                else:
                    found.extend(refs(v))
        elif isinstance(node, list):
            for v in node:
                found.extend(refs(v))
        return found

    def visit(name: str) -> None:
        if name in out or name not in all_schemas:
            return
        out.append(name)
        for r in refs(all_schemas[name]):
            visit(r)

    for op in ops:
        if op["response_type"]:
            visit(op["response_type"])
        for e in op["events"]:
            visit(e)
        if op["body"]:
            for r in refs(op["body"]["schema"]):
                visit(r)
    return out


class TypeWriter:
    """Python types of schemas. Inline objects with properties become TypedDicts named after where they sit."""

    def __init__(self, components: Dict[str, Schema]) -> None:
        self.components = components
        self.nested: Dict[str, Schema] = {}

    def nested_name(self, s: Schema, name: str) -> str:
        n, i = name, 2
        while (n in self.components or n in self.nested) and self.nested.get(n) is not s:
            n, i = f"{name}{i}", i + 1
        self.nested[n] = s
        return f'"{n}"'

    def py(self, s: Optional[Schema], owner: str = "") -> str:
        if not s:
            return "Any"
        if "$ref" in s:
            return f'"{ref_name(s["$ref"])}"'
        union = s.get("anyOf") or s.get("oneOf")
        if union:
            nullable = any(x.get("type") == "null" for x in union)
            rest = [x for x in union if x.get("type") != "null"]
            parts: List[str] = []
            for i, x in enumerate(rest):
                t = self.py(x, f"{owner}{i + 1}" if len(rest) > 1 else owner)
                if t not in parts:
                    parts.append(t)
            if "Any" in parts:
                return "Any"
            base = parts[0] if len(parts) == 1 else f"Union[{', '.join(parts)}]" if parts else "None"
            return f"Optional[{base}]" if nullable and base != "None" else base
        if s.get("allOf"):
            return "Dict[str, Any]"
        values = s.get("enum") if isinstance(s.get("enum"), list) else [s["const"]] if "const" in s else None
        if values and all(isinstance(v, str) or v is None for v in values) and any(v is not None for v in values):
            lit = "Literal[" + ", ".join(json.dumps(v) for v in values if v is not None) + "]"
            return f"Optional[{lit}]" if None in values else lit
        raw = s.get("type")
        types = raw if isinstance(raw, list) else [raw] if raw else []
        nullable = "null" in types
        types = [t for t in types if t != "null"]
        if len(types) != 1:
            if not types and s.get("properties") and owner:
                return self.nested_name(s, owner)
            return "Any"
        t = types[0]
        extra = s.get("additionalProperties") if isinstance(s.get("additionalProperties"), dict) else None
        if t == "string":
            base = "str"
        elif t == "integer":
            base = "int"
        elif t == "number":
            base = "float"
        elif t == "boolean":
            base = "bool"
        elif t == "array":
            base = f"List[{self.py(s.get('items'), owner + 'Item' if owner else '')}]"
        elif t == "object":
            if s.get("properties") and owner:
                base = self.nested_name(s, owner)
            elif extra:
                base = f"Dict[str, {self.py(extra, owner + 'Value' if owner else '')}]"
            else:
                base = "Dict[str, Any]"
        else:
            base = "Any"
        return f"Optional[{base}]" if nullable and base != "Any" else base

    def typed_dict(self, name: str, s: Schema) -> str:
        fields = "\n".join(f"        {json.dumps(k)}: {self.py(v, name + pascal(k))},"
                           for k, v in (s.get("properties") or {}).items())
        out = f"{name} = TypedDict(\n    {json.dumps(name)},\n    {{\n{fields}\n    }},\n    total=False,\n)\n"
        if s.get("description"):
            out += f'"""{doc_text(one_line(s["description"]))}"""\n'
        return out


def alias(t: str) -> str:
    """The right side of a type alias: a bare forward reference is no alias, Union["X"] is."""
    return f"Union[{t}]" if re.fullmatch(r'"[^"]*"', t) else t


def param_type(tw: TypeWriter, p: Schema) -> str:
    t = tw.py(p["schema"])
    if t.startswith("List["):
        return f"Union[{t}, str]"
    return "str" if t == "Any" else t


def qualify(t: str, known: set) -> str:
    """A type of types.py, as used from _api.py: quoted type names become _t.Name (literal values stay)."""
    return re.sub(r'"([A-Za-z0-9_]+)"', lambda m: f"_t.{m.group(1)}" if m.group(1) in known else m.group(0), t)


def generate(spec: Schema) -> Dict[Path, str]:
    ops = operations(spec)
    components = spec.get("components", {}).get("schemas", {})
    tw = TypeWriter(components)
    version = spec["info"]["version"]
    header = f"# Generated by scripts/generate.py from the Nidromo OpenAPI document {version}. Do not edit by hand.\n"

    # ---- types.py
    decls: List[str] = []
    for n in used_schemas(spec, ops):
        s = components[n]
        if s.get("properties") and not (s.get("anyOf") or s.get("oneOf") or s.get("allOf")):
            decls.append(tw.typed_dict(n, s))
        else:
            t = tw.py(s, n)
            # a bare forward reference is no alias: Union["X"] is
            decls.append(f"{n} = {alias(t)}\n")
    for op in ops:
        if op["body"]:
            s = op["body"]["schema"]
            name = pascal(op["name"]) + "Body"
            if s.get("properties") and "$ref" not in s:
                decls.append(tw.typed_dict(name, s))
            else:
                t = tw.py(s, name)
                decls.append(f"{name} = {alias(t)}\n")
            op["body_type"] = name
    done: set = set()
    more = True
    while more:
        more = False
        for n, s in list(tw.nested.items()):
            if n in done:
                continue
            done.add(n)
            more = True
            decls.append(tw.typed_dict(n, s))
    names = sorted({re.match(r"([A-Za-z0-9_]+) =", d).group(1) for d in decls})  # type: ignore[union-attr]
    types_py = (header + '"""Types of the Nidromo API answers (TypedDicts), generated from the OpenAPI document."""\n'
                "from typing import Any, Dict, List, Literal, Optional, TypedDict, Union\n\n"
                + "__all__ = [\n" + "".join(f"    {json.dumps(n)},\n" for n in names) + "]\n\n\n"
                + "\n\n".join(decls))

    # ---- _api.py
    methods: List[str] = []
    for op in ops:
        args = ["self"] + [f"{p['py']}: str" for p in op["path_params"]]
        if op["body"]:
            args.append(f"body: _t.{op['body_type']}" if op["body"]["required"] else f"body: Optional[_t.{op['body_type']}] = None")
        if op["query_params"]:
            args.append("*")
            args += [f"{p['py']}: {qualify(param_type(tw, p), set(names))}" for p in op["query_params"] if p["required"]]
            args += [f"{p['py']}: Optional[{qualify(param_type(tw, p), set(names))}] = None" for p in op["query_params"] if not p["required"]]
        if op["result"] == "text":
            ret = "str"
        elif op["result"] == "response":
            ret = "HTTPResponse"
        elif op["response_type"]:
            ret = f"_t.{op['response_type']}"
        else:
            ret = "Dict[str, Any]"
        lines = [f"{op['summary']} (``{op['method']} {op['path']}``)", op["description"]]
        params_doc = [f"    {p['py']}: {p['description']}" for p in op["path_params"] + op["query_params"] if p["description"]]
        if params_doc:
            lines.append("Args:\n" + "\n".join(params_doc))
        if op["events"]:
            lines.append("Read the messages with :meth:`events`; their data types: " + ", ".join(op["events"]) + ".")
        doc = '        """' + "\n\n".join(doc_text(x).replace("\n", "\n        ") for x in lines if x) + '\n        """'
        path_dict = "{" + ", ".join(f"{json.dumps(p['name'])}: {p['py']}" for p in op["path_params"]) + "}"
        query_dict = "{" + ", ".join(f"{json.dumps(p['name'])}: {p['py']}" for p in op["query_params"]) + "}"
        call_args = [json.dumps(op["method"]), json.dumps(op["path"])]
        if op["path_params"]:
            call_args.append(f"path_params={path_dict}")
        if op["query_params"]:
            call_args.append(f"query={query_dict}")
        if op["body"]:
            call_args.append("body=body")
        if op["result"] != "json":
            call_args.append(f"as_={json.dumps(op['result'])}")
        call = f"self.request({', '.join(call_args)})"
        sig = ", ".join(args)
        head = (f"    def {op['py']}({sig}) -> {ret}:" if len(sig) + len(op["py"]) + len(ret) < 100
                else f"    def {op['py']}(\n        " + ",\n        ".join(args) + f",\n    ) -> {ret}:")
        body_line = f"        return cast({json.dumps(ret)}, {call})"
        methods.append(f"{head}\n{doc}\n{body_line}\n")
    api_py = (header + '"""The endpoint methods of the Nidromo client."""\n'
              "from http.client import HTTPResponse\n"
              "from typing import Any, Dict, List, Literal, Optional, Union, cast\n\n"
              "from . import types as _t\n"
              "from ._client import NidromoClient\n\n"
              f"API_VERSION = {json.dumps(version)}\n"
              '"""Version of the OpenAPI document this client was generated from."""\n\n\n'
              "class Nidromo(NidromoClient):\n"
              '    """The Nidromo API client: one method per endpoint.\n\n'
              "    Each method answers the parsed JSON (``data`` and ``meta``), the text of a calendar or CSV file, or the open\n"
              "    HTTP response of a live stream or a binary file (close it when done), and raises :class:`NidromoError` for any\n"
              '    status other than 2xx.\n    """\n\n'
              + "\n".join(methods))
    # unused typing names are fine in generated code, but keep flake-style tools quiet
    api_py = api_py.replace("from typing import Any, Dict, List, Literal, Optional, Union, cast\n",
                            "from typing import Any, Dict, List, Literal, Optional, Union, cast  # noqa: F401\n")
    types_py = types_py.replace("from typing import Any, Dict, List, Literal, Optional, TypedDict, Union\n",
                                "from typing import Any, Dict, List, Literal, Optional, TypedDict, Union  # noqa: F401\n")
    return {TYPES_FILE: types_py, API_FILE: api_py}


def without_examples(node: Any) -> Any:
    """The spec without its example values (the generator does not need them; they only make the copy larger)."""
    if isinstance(node, dict):
        return {k: without_examples(v) for k, v in node.items() if k not in ("example", "examples")}
    if isinstance(node, list):
        return [without_examples(v) for v in node]
    return node


def main(argv: List[str]) -> int:
    if "--update-spec" in argv:
        with urllib.request.urlopen(SPEC_URL, timeout=60) as res:
            spec = json.loads(res.read().decode("utf-8"))
        SPEC_FILE.write_text(json.dumps(without_examples(spec), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"updated {SPEC_FILE}")
    spec = json.loads(SPEC_FILE.read_text(encoding="utf-8"))
    files = generate(spec)
    n = len(operations(spec))
    if "--check" in argv:
        stale = [p for p, code in files.items() if not p.exists() or p.read_text(encoding="utf-8") != code]
        if stale:
            print("not up to date (run python scripts/generate.py): " + ", ".join(str(p.relative_to(ROOT)) for p in stale),
                  file=sys.stderr)
            return 1
        print(f"generated files are up to date ({n} operations, spec {spec['info']['version']})")
        return 0
    for p, code in files.items():
        p.write_text(code, encoding="utf-8")
        print(f"wrote {p.relative_to(ROOT)}")
    print(f"{n} operations, spec {spec['info']['version']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
