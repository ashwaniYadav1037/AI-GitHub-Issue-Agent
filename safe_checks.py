"""Restricted, deterministic evaluation of a tiny arithmetic AST subset.

Never executes Python, imports user code, calls repository functions, or uses eval.
Only the known sum/len average pattern is eligible; everything else is skipped.
"""
import ast

def _average(source):
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    # Exactly one plain function, with optional module docstring.
    nodes = [n for n in tree.body if not (isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant) and isinstance(n.value.value,str))]
    if len(nodes)!=1 or not isinstance(nodes[0],ast.FunctionDef):
        return None
    f=nodes[0]; args=f.args
    if f.decorator_list or f.returns or args.defaults or args.kw_defaults or args.kwonlyargs or args.vararg or args.kwarg:
        return None
    names=args.posonlyargs+args.args
    if len(names)!=1 or names[0].annotation or names[0].arg in ("sum","len") or f.name in ("sum","len"):
        return None
    name=names[0].arg
    def call(n, fn):
        return (isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id==fn
                and len(n.args)==1 and not n.keywords and isinstance(n.args[0],ast.Name) and n.args[0].id==name)
    body=f.body
    if len(body) not in (1,2) or not isinstance(body[-1],ast.Return):
        return None
    r=body[-1].value
    if not (isinstance(r,ast.BinOp) and isinstance(r.op,ast.Div) and call(r.left,"sum") and call(r.right,"len")):
        return None
    guarded=len(body)==2
    if guarded:
        guard=body[0]
        if not (isinstance(guard,ast.If) and isinstance(guard.test,ast.UnaryOp) and isinstance(guard.test.op,ast.Not)
                and isinstance(guard.test.operand,ast.Name) and guard.test.operand.id==name and not guard.orelse
                and len(guard.body)==1 and isinstance(guard.body[0],ast.Return)
                and isinstance(guard.body[0].value,ast.Constant) and type(guard.body[0].value.value) is int
                and guard.body[0].value.value==0):
            return None
    return f.name,guarded

def check_average_patch(changes, issue):
    """Evaluate semantics for precisely recognized average ASTs using fixed inputs."""
    if "empty" not in (issue["title"]+" "+issue["body"]).lower():
        return []
    for c in changes:
        if not c["path"].endswith(".py"):continue
        old,new=_average(c["old_text"]),_average(c["new_text"])
        if not old or not new or old[0]!=new[0] or old[1] or not new[1]:
            continue
        # Evaluate only fixed semantics extracted from checked AST; no repository code execution.
        def interpret(shape, values):
            if shape[1] and not values:return 0
            return sum(values)/len(values)
        try:
            interpret(old,[])
        except ZeroDivisionError:
            if interpret(new,[]) == 0 and interpret(old,[3,5]) == interpret(new,[3,5]) == 4:
                return ["Restricted arithmetic AST check: original empty input fails; proposed empty input returns 0; nonempty [3, 5] remains 4. Not a repository runtime test."]
    return []
