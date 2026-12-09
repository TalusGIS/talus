"""A form's expressions, read once into a small tree so the importer can recognise a few fixed shapes.

XLSForm writes its logic as XPath-like expressions (`${score} >= 3`, `concat(${street_no}, ' ', ${street})`). Talus
stores no expressions: a calculation is one named operation with its inputs, a "show when" rule one condition. So the
importer reads an expression **once**, into the tree below, and compares the tree with a short list of shapes, each of
which is exactly one of those operations or conditions. A tree that matches no shape is reported to the person
importing; nothing of it is kept. Nothing here works an expression out: there is no evaluator, only the tree.

The reading is bounded: an expression longer than MAX_CHARS, or nested deeper than MAX_DEPTH, is not read, nor is one
whose tree is taller than MAX_HEIGHT (brackets and calls are not the only way down: `1+1+1+...` is one level deeper
for every term). The tokenizer walks the text once, character by character. A number too large to be one is not
read as a number.

Tree nodes are tuples:
  ("ref", name)            ${name}
  ("self",)                .
  ("num", value)           a number (float)
  ("str", text)            'text' or "text"
  ("call", name, [args])   name(arg, ...)
  ("bin", op, left, right) or, and, = != < <= > >=, + - * div mod
  ("neg", node)            -node
"""
from __future__ import annotations

import math
from typing import Any

MAX_CHARS = 2000
MAX_DEPTH = 50  # brackets and calls inside one another
# Nodes from the top of the tree to its deepest leaf. A chain of n terms joined by one operator is n deep, because
# each operator's left side is the chain before it. The longest chain the importer can use is a list of alternatives
# (`${a} = 'x' or ${a} = 'y' or ...`), and about 170 of the shortest fit in MAX_CHARS, so nothing it could have
# converted is lost; a chain of a thousand one-character terms, which also fits, is refused here, where every reader
# of the tree is protected at once.
MAX_HEIGHT = 250

Node = tuple[Any, ...]


class ExprError(Exception):
    """The expression could not be read into a tree (too long, too deep, or not well-formed)."""


_NAME_START = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_@")
_NAME_CHAR = _NAME_START | set("0123456789-.:")
_WORD_OPS = {"and", "or", "div", "mod"}


def tokenize(text: str) -> list[tuple[str, Any]]:
    if len(text) > MAX_CHARS:
        raise ExprError("too long")
    toks: list[tuple[str, Any]] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            i += 1
            continue
        if ch == "$" and text.startswith("${", i):
            j = text.find("}", i + 2)
            if j < 0:
                raise ExprError("unclosed ${")
            name = text[i + 2:j].strip()
            if not name:
                raise ExprError("empty ${}")
            toks.append(("ref", name))
            i = j + 1
            continue
        if ch in "'\"":
            j = text.find(ch, i + 1)
            if j < 0:
                raise ExprError("unclosed quote")
            toks.append(("str", text[i + 1:j]))
            i = j + 1
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and text[i + 1].isdigit()):
            j = i
            while j < n and (text[j].isdigit() or text[j] == "."):
                j += 1
            try:
                value = float(text[i:j])
            except ValueError:
                raise ExprError("bad number")
            if not math.isfinite(value):        # hundreds of digits: no longer a number, and not one JSON can hold
                raise ExprError("bad number")
            toks.append(("num", value))
            i = j
            continue
        if ch == ".":
            toks.append(("self", None))
            i += 1
            continue
        if ch in _NAME_START:
            j = i + 1
            # a '-' belongs to a name only when a letter follows it (decimal-date-time), never "a -b"
            while j < n and (text[j] in _NAME_CHAR):
                if text[j] == "-" and not (j + 1 < n and text[j + 1].isalpha()):
                    break
                j += 1
            word = text[i:j]
            toks.append(("op", word) if word in _WORD_OPS else ("name", word))
            i = j
            continue
        two = text[i:i + 2]
        if two in ("!=", "<=", ">="):
            toks.append(("op", two))
            i += 2
            continue
        if ch in "=<>+-*":
            toks.append(("op", ch))
            i += 1
            continue
        if ch in "(),":
            toks.append((ch, None))
            i += 1
            continue
        raise ExprError("unexpected character")
    return toks


_LEVELS: list[set[str]] = [{"or"}, {"and"}, {"=", "!="}, {"<", "<=", ">", ">="}, {"+", "-"}, {"*", "div", "mod"}]


class _Parser:
    def __init__(self, toks: list[tuple[str, Any]]):
        self.toks = toks
        self.i = 0

    def peek(self) -> tuple[str, Any] | None:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def take(self) -> tuple[str, Any]:
        t = self.peek()
        if t is None:
            raise ExprError("ends too soon")
        self.i += 1
        return t

    def expr(self, level: int = 0, depth: int = 0) -> Node:
        if depth > MAX_DEPTH:
            raise ExprError("too deep")
        if level == len(_LEVELS):
            return self.unary(depth)
        left = self.expr(level + 1, depth)
        while True:
            t = self.peek()
            if t is None or t[0] != "op" or t[1] not in _LEVELS[level]:
                return left
            self.take()
            right = self.expr(level + 1, depth)
            left = ("bin", t[1], left, right)

    def unary(self, depth: int) -> Node:
        t = self.peek()
        if t is not None and t == ("op", "-"):
            self.take()
            return ("neg", self.primary(depth + 1))
        return self.primary(depth)

    def primary(self, depth: int) -> Node:
        if depth > MAX_DEPTH:
            raise ExprError("too deep")
        kind, val = self.take()
        if kind in ("ref", "num", "str"):
            return (kind, val)
        if kind == "self":
            return ("self",)
        if kind == "(":
            inner = self.expr(0, depth + 1)
            if self.take()[0] != ")":
                raise ExprError("unclosed (")
            return inner
        if kind == "name":
            if self.peek() is not None and self.peek()[0] == "(":
                self.take()
                args: list[Node] = []
                if self.peek() is not None and self.peek()[0] == ")":
                    self.take()
                    return ("call", val, args)
                while True:
                    args.append(self.expr(0, depth + 1))
                    k = self.take()[0]
                    if k == ")":
                        return ("call", val, args)
                    if k != ",":
                        raise ExprError("expected , or )")
            return ("name", val)
        raise ExprError("unexpected token")


def parse(text: str) -> Node:
    """The tree of one expression. Raises ExprError."""
    toks = tokenize(text.strip())
    if not toks:
        raise ExprError("empty")
    p = _Parser(toks)
    node = p.expr()
    if p.peek() is not None:
        raise ExprError("trailing text")
    if _taller_than(node, MAX_HEIGHT):
        raise ExprError("too long")
    return node


def _children(node: Node) -> list[Node]:
    if node[0] == "bin":
        return [node[2], node[3]]
    if node[0] == "neg":
        return [node[1]]
    if node[0] == "call":
        return node[2]
    return []


def _taller_than(node: Node, limit: int) -> bool:
    """Whether the tree is more than `limit` nodes from top to deepest leaf. Walked with a list, not by calling
    itself: the tree it measures may be the one too tall to walk that way."""
    todo = [(node, 1)]
    while todo:
        n, height = todo.pop()
        if height > limit:
            return True
        todo.extend((c, height + 1) for c in _children(n))
    return False


# --- small helpers the shapes use ---------------------------------------------------------------------------------

def is_call(node: Node, name: str, nargs: int | None = None) -> bool:
    return node[0] == "call" and node[1] == name and (nargs is None or len(node[2]) == nargs)


def flatten(node: Node, op: str) -> list[Node]:
    """`a op b op c` as [a, b, c] (left-nested, as the parser builds it)."""
    out: list[Node] = []
    todo = [node]
    while todo:
        n = todo.pop()
        if n[0] == "bin" and n[1] == op:
            todo.append(n[3])       # the right side waits while the left side, which comes first, is opened
            todo.append(n[2])
        else:
            out.append(n)
    return out


def walk(node: Node):
    """Every node of the tree, a node before what is under it and left before right. Walked with a list, not by
    calling itself, so a tall tree costs no depth of calls."""
    todo = [node]
    while todo:
        n = todo.pop()
        yield n
        todo.extend(reversed(_children(n)))


def literal(node: Node) -> Any:
    """A plain value: a string, a number (a whole one as int), or None if the node is not one."""
    if node[0] == "str":
        return node[1]
    if node[0] == "num":
        v = node[1]
        return int(v) if float(v).is_integer() else v
    if node[0] == "neg" and node[1][0] == "num":
        v = -node[1][1]
        return int(v) if float(v).is_integer() else v
    return None


def number(node: Node) -> float | None:
    v = literal(node)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
