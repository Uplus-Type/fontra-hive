"""A small reader of the OpenStep plists of Glyphs files (Glyphs 3), in pure
Python, for the tests: :func:`load` gives the file's data as dicts, lists,
strings and numbers, without glyphsLib (what the tests compare must not
depend on what they test)."""
import re

_ws = re.compile(r'(\s+|//[^\n]*\n|/\*.*?\*/)+', re.S)
_bare = re.compile(r'[A-Za-z0-9_.$:/\-+]+')


class Parser:
    def __init__(self, text):
        self.t = text
        self.i = 0

    def skip(self):
        m = _ws.match(self.t, self.i)
        if m:
            self.i = m.end()

    def value(self):
        self.skip()
        c = self.t[self.i]
        if c == '{':
            return self.dict()
        if c == '(':
            return self.array()
        if c == '"':
            return self.string()
        if c == '<':
            j = self.t.index('>', self.i)
            s = self.t[self.i:j + 1]
            self.i = j + 1
            return s
        m = _bare.match(self.t, self.i)
        if not m:
            raise ValueError('bad token at %d: %r' % (self.i, self.t[self.i:self.i + 40]))
        self.i = m.end()
        s = m.group(0)
        try:
            if re.fullmatch(r'-?\d+', s):
                return int(s)
            if re.fullmatch(r'-?\d*\.\d+(e-?\d+)?', s):
                return float(s)
        except ValueError:
            pass
        return s

    def string(self):
        self.i += 1
        out = []
        while True:
            c = self.t[self.i]
            if c == '\\':
                n = self.t[self.i + 1]
                if n == 'n':
                    out.append('\n')
                    self.i += 2
                elif n == 't':
                    out.append('\t'); self.i += 2
                elif n == 'U':
                    out.append(chr(int(self.t[self.i + 2:self.i + 6], 16))); self.i += 6
                elif n.isdigit():
                    out.append(chr(int(self.t[self.i + 1:self.i + 4], 8))); self.i += 4
                else:
                    out.append(n); self.i += 2
            elif c == '"':
                self.i += 1
                return ''.join(out)
            else:
                out.append(c); self.i += 1

    def dict(self):
        self.i += 1
        d = {}
        while True:
            self.skip()
            if self.t[self.i] == '}':
                self.i += 1
                return d
            k = self.value()
            self.skip()
            assert self.t[self.i] == '=', self.t[self.i:self.i + 40]
            self.i += 1
            v = self.value()
            self.skip()
            if self.t[self.i] == ';':
                self.i += 1
            d[k] = v

    def array(self):
        self.i += 1
        a = []
        while True:
            self.skip()
            if self.t[self.i] == ')':
                self.i += 1
                return a
            a.append(self.value())
            self.skip()
            if self.t[self.i] == ',':
                self.i += 1


def load(path):
    with open(path, encoding='utf-8') as f:
        return Parser(f.read()).value()
