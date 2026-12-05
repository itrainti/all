import ast

src = open('esp32.py', encoding='utf-8').read()
tree = ast.parse(src)

# 收集模块级全局名
module_names = set()
for node in tree.body:
    if isinstance(node, ast.Assign):
        for t in node.targets:
            if isinstance(t, ast.Name):
                module_names.add(t.id)
    elif isinstance(node, ast.FunctionDef):
        module_names.add(node.name)
    elif isinstance(node, ast.Import) or isinstance(node, ast.ImportFrom):
        for a in node.names:
            module_names.add(a.asname or a.name.split('.')[0])

print('=== set_servo 引用的标识符是否都在模块级/内置 ===')
for node in ast.walk(tree):
    if isinstance(node, ast.FunctionDef) and node.name == 'set_servo':
        local = set()
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, (ast.Store,)):
                local.add(sub.id)
        used = set()
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                if sub.id not in local:
                    used.add(sub.id)
        print('  set_servo 用到的非局部名字:', sorted(used))
        for u in sorted(used):
            print('    -', u, ':: 在模块级?', u in module_names or u in ('max', 'min', 'int'))

print()
print('=== execute 函数用到的非局部名字 ===')
for node in ast.walk(tree):
    if isinstance(node, ast.FunctionDef) and node.name == 'execute':
        used = set()
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                used.add(sub.id)
        local = {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        fr = sorted(u for u in used if u not in local and u != 'self')
        print('  非局部:', fr)
        for u in fr:
            print('    -', u, ':: 在模块级?', u in module_names)
