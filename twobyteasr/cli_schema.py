"""Transport-only JSON Schema projection for agy's RE2 regex parser.

The complete original schema remains in the authored prompt and Python
validation. This projection never changes or sanitizes a generated document.
"""
import copy

def re2_schema(schema):
    value=copy.deepcopy(schema)
    def visit(node):
        if isinstance(node,list):
            for row in node:visit(row)
        elif isinstance(node,dict):
            pattern=node.get('pattern')
            if pattern==r'^(?!\s*$)[^\r\n\x00-\x1f]+$':
                node['pattern']=r'^[^\r\n\x00-\x1f]+$'
                node.setdefault('allOf',[]).append({'pattern':r'\S'})
            elif pattern==r'[uU][rR][lL]\((?!\s*#)':
                node['pattern']=r'[uU][rR][lL]\(\s*[^#\s]'
            for child in node.values():visit(child)
    visit(value);return value
