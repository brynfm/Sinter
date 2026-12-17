"""shlex.shlex in linear time, for guard_shell.py (FR-M5: split from it). A part of its own: guard.py loads it by path
before guard_shell.py, which takes it from sys.modules (never the cwd); guard.py re-exports LinearShellLexer."""
import shlex


class LinearShellLexer(shlex.shlex):
    """shlex.shlex in linear time (j452): stdlib read_token grows `self.token +=`, an attribute, which CPython copies
    whole each time (in-place append is for locals only): O(n^2) on a long word. Same tokens, errors and end state as
    stdlib on every input (tests/test_antigravity_guard_lexer.py); read_token's text checked identical on 3.8, 3.13
    and 3.14 only (2026-12, not 3.10-3.12). last_quoted (j590): the last token held a quote or an escape (bash reads no
    keyword in it)."""

    last_quoted = False

    def read_token(self):
        # Copy of CPython 3.13.5 Lib/shlex.py shlex.read_token (PSF License); self.token gathered in `parts`.
        # Every piece appended is non-empty, so `parts` is truthy exactly when the stdlib's self.token is.
        parts = [self.token] if self.token else []
        quoted = escaped = False
        escapedstate = ' '
        try:
            while True:
                if self.punctuation_chars and self._pushback_chars:
                    nextchar = self._pushback_chars.pop()
                else:
                    nextchar = self.instream.read(1)
                if nextchar == '\n':
                    self.lineno += 1
                if self.debug >= 3:
                    print("shlex: in state %r I see character: %r" % (self.state, nextchar))
                if self.state is None:
                    parts.clear()  # past end of file
                    break
                elif self.state == ' ':
                    if not nextchar:
                        self.state = None  # end of file
                        break
                    elif nextchar in self.whitespace:
                        if self.debug >= 2:
                            print("shlex: I see whitespace in whitespace state")
                        if parts or (self.posix and quoted):
                            break  # emit current token
                        else:
                            continue
                    elif nextchar in self.commenters:
                        self.instream.readline()
                        self.lineno += 1
                    elif self.posix and nextchar in self.escape:
                        escapedstate = 'a'
                        self.state = nextchar
                        escaped = True
                    elif nextchar in self.wordchars:
                        parts[:] = [nextchar]
                        self.state = 'a'
                    elif nextchar in self.punctuation_chars:
                        parts[:] = [nextchar]
                        self.state = 'c'
                    elif nextchar in self.quotes:
                        if not self.posix:
                            parts[:] = [nextchar]
                        self.state = nextchar
                    elif self.whitespace_split:
                        parts[:] = [nextchar]
                        self.state = 'a'
                    else:
                        parts[:] = [nextchar]
                        if parts or (self.posix and quoted):
                            break  # emit current token
                        else:
                            continue
                elif self.state in self.quotes:
                    quoted = True
                    if not nextchar:  # end of file
                        if self.debug >= 2:
                            print("shlex: I see EOF in quotes state")
                        raise ValueError("No closing quotation")
                    if nextchar == self.state:
                        if not self.posix:
                            parts.append(nextchar)
                            self.state = ' '
                            break
                        else:
                            self.state = 'a'
                    elif self.posix and nextchar in self.escape and self.state in self.escapedquotes:
                        escapedstate = self.state
                        self.state = nextchar
                    else:
                        parts.append(nextchar)
                elif self.state in self.escape:
                    if not nextchar:  # end of file
                        if self.debug >= 2:
                            print("shlex: I see EOF in escape state")
                        raise ValueError("No escaped character")
                    # In posix shells, only the quote itself or the escape character may be escaped within quotes.
                    if escapedstate in self.quotes and nextchar != self.state and nextchar != escapedstate:
                        parts.append(self.state)
                    parts.append(nextchar)
                    self.state = escapedstate
                elif self.state in ('a', 'c'):
                    if not nextchar:
                        self.state = None  # end of file
                        break
                    elif nextchar in self.whitespace:
                        if self.debug >= 2:
                            print("shlex: I see whitespace in word state")
                        self.state = ' '
                        if parts or (self.posix and quoted):
                            break  # emit current token
                        else:
                            continue
                    elif nextchar in self.commenters:
                        self.instream.readline()
                        self.lineno += 1
                        if self.posix:
                            self.state = ' '
                            if parts or (self.posix and quoted):
                                break  # emit current token
                            else:
                                continue
                    elif self.state == 'c':
                        if nextchar in self.punctuation_chars:
                            parts.append(nextchar)
                        else:
                            if nextchar not in self.whitespace:
                                self._pushback_chars.append(nextchar)
                            self.state = ' '
                            break
                    elif self.posix and nextchar in self.quotes:
                        self.state = nextchar
                    elif self.posix and nextchar in self.escape:
                        escapedstate = 'a'
                        self.state = nextchar
                        escaped = True
                    elif (nextchar in self.wordchars or nextchar in self.quotes
                          or (self.whitespace_split and nextchar not in self.punctuation_chars)):
                        parts.append(nextchar)
                    else:
                        if self.punctuation_chars:
                            self._pushback_chars.append(nextchar)
                        else:
                            self.pushback.appendleft(nextchar)
                        if self.debug >= 2:
                            print("shlex: I see punctuation in word state")
                        self.state = ' '
                        if parts or (self.posix and quoted):
                            break  # emit current token
                        else:
                            continue
        finally:
            self.token = ''.join(parts)  # an error leaves the partial token, as stdlib's does
        result = self.token
        self.token = ''
        self.last_quoted = quoted or escaped
        if self.posix and not quoted and result == '':
            result = None
        if self.debug > 1:
            if result:
                print("shlex: raw token=" + repr(result))
            else:
                print("shlex: raw token=EOF")
        return result
