import sys
import regex as re
from enum import IntEnum

from xml.etree import ElementTree as ET


_DEBUG = 0

class TokenType(IntEnum):
    INVALID          = -2,
    EOF              = -1,
    ANY              =  0,
    LEVEL            =  1,
    CODE             =  2,
    UUID             =  3,
    TEXT             =  4,


class Token(object):
    def __init__(self, token_type=None, string_value='', number_value=0):
        super().__init__()
        self.token_type = token_type
        self.string_value = string_value
        self.number_value = number_value
    
    def __str__(self):
        return self.string_value
    
    def __repr__(self):
        return '«%s: %s»' % (self.token_type.name, self.string_value)
    
    def __eq__(self, that):
        if not isinstance(that, Token):
            return False
        return (
            self.token_type   == that.token_type   and
            self.number_value == that.number_value and
            self.string_value == that.string_value
        )
    
    def is_eof(self):
        return self.token_type == TokenType.EOF


class Tokenizer(object):
    def __init__(self, string):
        self.string = string
        self.tokens = self.tokenize(string)
        self.offset = -1
    
    def tokenize(self, string):
        lines = re.split(r'\n+', string)
        whitespace_regex = re.compile(r'\s+', flags=0)
        tokens = []
        for line in lines:
            line = line.strip()
            chunks = whitespace_regex.split(line, maxsplit=2)
            if len(chunks[0]) and not chunks[0].isdigit():
                token = Token(token_type=TokenType.INVALID)
                tokens.append(token)
                break
            elif len(chunks[0]):
                tokens.append(Token(token_type=TokenType.LEVEL, string_value=chunks[0], number_value=int(chunks[0])))
                if chunks[1][0] == '@' and chunks[1][-1] == '@':
                    # tokens.append(Token(token_type=TokenType.UUID, string_value=chunks[1][1:-1]))
                    tokens.append(Token(token_type=TokenType.UUID, string_value=chunks[1]))
                    assert len(chunks) > 2, line
                    tokens.append(Token(token_type=TokenType.CODE, string_value=chunks[2]))
                else:
                    tokens.append(Token(token_type=TokenType.CODE, string_value=chunks[1]))
                    if len(chunks) > 2:
                        if chunks[2][0] == '@' and chunks[2][-1] == '@':
                            # tokens.append(Token(token_type=TokenType.UUID, string_value=chunks[2][1:-1]))
                            tokens.append(Token(token_type=TokenType.UUID, string_value=chunks[2]))
                        else:
                            tokens.append(Token(token_type=TokenType.TEXT, string_value=chunks[2]))
        tokens.append(Token(token_type=TokenType.EOF))
        return tokens
    
    def next(self):
        self.offset += 1
        return self.tokens[self.offset]


class Assembly(object):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.index = 0
        self.gathers = True
        self.tokens = None
        self.level = -1
        self.line_number = 0
        self.target = None
    
    def __repr__(self):
        buf = '['
        buf += ', '.join([str(tok) for tok in self.stack])
        buf += ']'
        if self.gathers and self.tokens:
            buf += '/'.join([str(tok) for tok in self.tokens])
            buf += '^'
        return buf
    
    def consume(self, tok):
        self.push(tok)
        self.index += 1
        if self.gathers:
            if not self.tokens:
                self.tokens = []
            self.tokens.append(tok)
    
    def pop(self):
        res = None
        if not self.is_stack_empty:
            res = self.stack.pop()
        return res
    
    def peek(self):
        res = None
        if not self.is_stack_empty:
            res = self.stack[-1]
        return res
    
    def push(self, obj):
        assert obj is not None
        # print('PUSHING: %s' % repr(obj))
        self.stack.append(obj)
    
    @property
    def is_stack_empty(self):
        return 0 == len(self.stack)
    
    def objects_above(self, fence):
        res = []
        while not self.is_stack_empty:
            obj = self.pop()
            if obj == fence:
                self.push(obj)
                break
            else:
                res.append(obj)
        return res


class Node(object):
    attributes = {}

class PersonNode(Node):
    pass
class FactNode(Node):
    pass

class ParseException(Exception):
    def __init__(self, message):
        super().__init__()
        self.message = message
    
    def __str__(self):
        return self.message
    
    def __repr__(self):
        return '%s: %s' % (type(self), self.message)


class BaseParser(object):
    def predicts_string(self, *strings):
        actual = self.ls(1)
        return actual in strings
    
    def predicts(self, *token_types):
        actual = self.la(1)
        return actual in token_types
    
    def match(self, expected, discard=False):
        tok = self.lt(1)
        actual = tok.token_type
        matches = (actual == expected) or (TokenType.ANY == expected and not tok.is_eof())
        if matches:
            self.consume(tok)
            if discard:
                self.discard()
        else:
            func_name = sys._getframe(1).f_code.co_name
            func_name = func_name.replace('_', ' ').upper()
            msg = 'Syntax Error in %s, Expected: %s, Found: %s, %s' % (func_name, expected.name, tok, self.assembly)
            msg = msg.replace('EOF', 'END OF CODE')
            raise ParseException(msg)
    
    def consume(self, tok):
        if not tok.is_eof():
            self.assembly.consume(tok)
            self.p += 1
        if len(self.lookahead) == self.p:
            self.p = 0
            del self.lookahead[:] # size goes to 0, but retains memory on heap?
        self.sync(1)
    
    def discard(self):
        assert not self.assembly.is_stack_empty
        self.assembly.pop()
    
    def sync(self, i):
        last_needed_index = self.p + i - 1
        last_full_index = len(self.lookahead) - 1
        if last_needed_index > last_full_index: # out of tokens?
            n = last_needed_index - last_full_index
            self.fill(n)
    
    def fill(self, n):
        for i in range(n):
            tok = self.tokenizer.next()
            self.lookahead.append(tok)
    
    def lt(self, i):
        self.sync(i)
        idx = self.p + i - 1
        assert idx < len(self.lookahead)
        tok = self.lookahead[idx]
        return tok
    
    def la(self, i):
        return self.lt(i).token_type
    
    def ls(self, i):
        return self.lt(i).string_value
    
    def ln(self, i):
        return self.lt(i).number_value


class Parser(BaseParser):
    def __init__(self):
        super().__init__()
        self.assembler = Assembler()
    
    def parse(self, string):
        self.p = 0
        self.lookahead = []
        self.assembly = Assembly()
        self.tokenizer = Tokenizer(string)
        try:
            self._document()
            self._eof()
        except ParseException as ex:
            print(ex.message)
            raise ex
        root = ET.ElementTree(self.assembly.target)
        return root
    
    def _eof(self):
        self.match(TokenType.EOF)
    
    def _document(self):
        self.assembler.will_start_document(self.assembly)
        while self.predicts(TokenType.LEVEL):
            self.assembly.line_number += 1
            self._line()
        self.assembler.did_finish_document(self.assembly)
    
    def _line(self):
        self.match(TokenType.LEVEL)
        self.assembler.did_match_level(self.assembly)
        # CODE 
        if self.predicts(TokenType.CODE):
            self.match(TokenType.CODE)
            if self.predicts(TokenType.UUID):
                self.match(TokenType.UUID)
                self.assembler.did_match_ref_line(self.assembly)
            elif self.predicts(TokenType.TEXT):
                self.match(TokenType.TEXT)
                self.assembler.did_match_literal_line(self.assembly)
            else:
                self.assembler.did_match_code_line(self.assembly)
        # UUID
        else:
            self.match(TokenType.UUID)
            self.match(TokenType.CODE)
            self.assembler.did_match_decl_line(self.assembly)


class Assembler(object):
    def __init__(self):
        super().__init__()
        self.builder = ET.TreeBuilder()
        self.root_name = '__ROOT__'
        self.debug = _DEBUG
    
    def will_start_document(self, assembly):
        self.builder.start(self.root_name, {})
    
    def did_finish_document(self, assembly):
        self.builder.end(self.root_name)
        root = self.builder.close()
        assert isinstance(root, ET.Element), root
        assembly.target = root
    
    def did_match_level(self, assembly):
        old_level = assembly.level
        new_level = assembly.pop().number_value
        assembly.level = new_level
        if new_level > old_level:
            # up/push
            pass
        else:
            assert new_level <= old_level, 'wha?'
            # down/pop
            self.log(f'LINE: {assembly.line_number}')
            self.log(f'OLD: {old_level} NEW: {new_level}')
            self.log(f'MUST POP {old_level - new_level}')
            self.log(assembly.stack)
            while old_level >= new_level:
                old_level -= 1
                code = assembly.pop()
                self.builder.end(code)
    
    def log(self, msg):
        if self.debug:
           print(msg) 
    
    def start(self, code, **kwargs):
        self.log(f'START {code} {kwargs}')
        self.builder.start(code, {key: str(val) for key, val in kwargs.items()})
    
    def data(self, text):
        self.log(f'DATA {text}')
        self.builder.data(text)
    
    def end(self, code):
        self.log(f'END {code}')
        self.builder.end(code)
    
    # level 0
    # ex: 0 @I380186521710@ INDI
    # has children
    def did_match_decl_line(self, assembly):
        code = assembly.pop().string_value
        atid = assembly.pop().string_value
        assert 0 == assembly.level, f'{atid}, {code}'
        self.start(code, atid=atid) #, level=assembly.level)
        assembly.push(code)
    
    # ex: 1 BIRT
    # has children
    def did_match_code_line(self, assembly):
        code = assembly.pop().string_value
        self.start(code) #, level=assembly.level)
        assembly.push(code)
    
    # ex: 1 FAMC @F171@
    # ex: 2 SOUR @S1419455348@
    # optional children
    def did_match_ref_line(self, assembly):
        atid = assembly.pop().string_value
        code = assembly.pop().string_value
        self.start(code, ref=atid) #, level=assembly.level)
        assembly.push(code)
    
    # ex: 2 DATE 1977
    # ex: 2 PLAC Ohio, USA
    # optional children
    def did_match_literal_line(self, assembly):
        text = assembly.pop().string_value
        code = assembly.pop().string_value
        self.start(code, value=text) #level=assembly.level)
        assembly.push(code)
